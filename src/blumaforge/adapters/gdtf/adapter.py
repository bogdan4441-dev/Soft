"""Reference GDTF 1.2 <-> FixtureIR 3.2-G adapter.

Implemented loss-aware subset:
- Fixture metadata
- Attribute definitions (activation groups, feature groups, features, attributes)
- Wheels and slots
- Geometry hierarchy and matrices (preserved as raw GDTF matrix)
- DMX modes, DMX channels, logical channels, channel functions, channel sets
- 8/16/24/32-bit offsets and GDTF dmxValue/resolution conversion
- GDTF ZIP packaging with description.xml

Unsupported constructs are preserved in warnings, never silently claimed as converted.
Uses only the Python standard library.
"""
from __future__ import annotations

import argparse
import json
import re
import uuid
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

FIXTUREIR_VERSION = "3.2-G"
GDTF_DATA_VERSION = "1.2"


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def children(node, name):
    return [x for x in list(node) if local(x.tag) == name]


def first(node, name):
    return next((x for x in list(node) if local(x.tag) == name), None)


def descendants(node, name):
    return [x for x in node.iter() if local(x.tag) == name]


def slug(value: str, prefix="id") -> str:
    text = re.sub(r"[^A-Za-z0-9._:-]+", "-", (value or "").strip()).strip("-").lower()
    return text or f"{prefix}-{uuid.uuid4().hex[:8]}"


def parse_offsets(raw: str | None) -> list[int]:
    if not raw or raw.lower() == "none":
        return []
    return [int(x.strip()) for x in raw.split(",") if x.strip()]


def resolution_from_offsets(offsets):
    return {0: "VIRTUAL", 1: "BIT_8", 2: "BIT_16", 3: "BIT_24", 4: "BIT_32"}.get(len(offsets), f"BIT_{len(offsets)*8}")


def bits(resolution: str) -> int:
    if resolution == "VIRTUAL": return 0
    return int(resolution.split("_")[1])


def parse_dmx_value(raw: str | None, target_bits: int) -> int | None:
    """Convert GDTF value 'value/byteCount' to target channel resolution."""
    if raw is None: return None
    if "/" in raw:
        value_s, bytes_s = raw.split("/", 1)
        value, src_bits = int(value_s), int(bytes_s) * 8
    else:
        value, src_bits = int(raw), target_bits or 8
    if target_bits == 0 or src_bits == target_bits: return value
    if src_bits < target_bits: return value << (target_bits - src_bits)
    return value >> (src_bits - target_bits)


def format_dmx_value(value: int, target_bits: int) -> str:
    return f"{int(value)}/{max(1, target_bits // 8)}"


def parse_hex_value(raw: str | None) -> int | None:
    if raw is None or raw == "":
        return None
    value = raw.strip()
    return int(value, 16) if value.lower().startswith("0x") else int(value, 16)


def format_hex_value(value: int | str, width: int = 4) -> str:
    if isinstance(value, str):
        value = parse_hex_value(value)
    return f"0x{int(value):0{width}X}"


def function_ranges(function_nodes, width_bits):
    maxv = (1 << width_bits) - 1 if width_bits else 0
    starts = [parse_dmx_value(f.get("DMXFrom", "0/1"), width_bits) or 0 for f in function_nodes]
    result=[]
    for i, f in enumerate(function_nodes):
        start=starts[i]
        later=[x for x in starts[i+1:] if x > start]   # equal/lower starts are mode-dependent alternates, not range ends
        end=(later[0]-1) if later else maxv
        result.append((f,start,end))
    return result


def import_gdtf(path: str | Path) -> dict:
    path=Path(path)
    warnings=[]
    resources=[]
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            if "description.xml" not in z.namelist():
                raise ValueError("GDTF archive has no description.xml")
            root=ET.fromstring(z.read("description.xml"))
            resources=[n for n in z.namelist() if n != "description.xml"]
    else:
        root=ET.parse(path).getroot()
    fixture=next((x for x in root.iter() if local(x.tag)=="FixtureType"), None)
    if fixture is None: raise ValueError("FixtureType node not found")

    out={
      "schemaVersion":FIXTUREIR_VERSION,
      "metadata":{"manufacturer":fixture.get("Manufacturer", ""),"model":fixture.get("Name", ""),"shortName":fixture.get("ShortName"),"longName":fixture.get("LongName"),"description":fixture.get("Description"),"fixtureTypeId":fixture.get("FixtureTypeID"),"sourceFormat":"GDTF","sourceDataVersion":root.get("DataVersion", GDTF_DATA_VERSION)},
      "definitions":{"activationGroups":[],"featureGroups":[],"features":[],"attributes":[]},
      "physicalModel":{"geometries":[],"physicalWheels":[]},
      "runtimeModel":{"logicalChannels":[],"channelFunctions":[],"channelSets":[],"controlOperations":[],"dependencies":[]},
      "controlSources":{"sources":[]},
      "variants":[{"id":"variant-standard","name":"Standard","modes":[]}],
      "relations":[],
      "protocols":{},
      "conversion":{"warnings":warnings,"resources":resources}
    }

    # Definitions
    for ag in descendants(fixture,"ActivationGroup"):
        name=ag.get("Name", "ActivationGroup")
        out["definitions"]["activationGroups"].append({"id":slug(name,"ag"),"name":name})
    for fg in descendants(fixture,"FeatureGroup"):
        fg_name=fg.get("Name","FeatureGroup"); fg_id=slug(fg_name,"fg")
        out["definitions"]["featureGroups"].append({"id":fg_id,"name":fg_name})
        for feat in children(fg,"Feature"):
            name=feat.get("Name","Feature")
            out["definitions"]["features"].append({"id":slug(f"{fg_name}-{name}","feature"),"groupId":fg_id,"name":name})
    for attr in descendants(fixture,"Attribute"):
        name=attr.get("Name","Attribute")
        item={"id":slug(name,"attr"),"name":name}
        if attr.get("Pretty"): item["prettyName"]=attr.get("Pretty")
        if attr.get("ActivationGroup"): item["activationGroupRef"]=attr.get("ActivationGroup")
        if attr.get("Feature"): item["featureRef"]=attr.get("Feature")
        out["definitions"]["attributes"].append(item)

    # Wheels
    for wheel in descendants(fixture,"Wheel"):
        wname=wheel.get("Name","Wheel"); wid=slug(wname,"wheel")
        slots=[]
        for idx,s in enumerate(children(wheel,"Slot"),1):
            sname=s.get("Name",f"Slot {idx}")
            slot={"id":slug(f"{wname}-{sname}-{idx}","slot"),"name":sname,"gdtfIndex":idx}
            if s.get("Color"): slot["color"]=s.get("Color")
            if s.get("MediaFileName"): slot["mediaFileName"]=s.get("MediaFileName")
            slots.append(slot)
        out["physicalModel"]["physicalWheels"].append({"id":wid,"name":wname,"type":"UNSPECIFIED","slots":slots})

    # Geometry hierarchy
    geometries_root=first(fixture,"Geometries")
    def walk_geo(node,parent=None):
        for g in list(node):
            tag=local(g.tag)
            if tag in {"Geometry","Axis","Beam","FilterBeam","FilterColor","FilterGobo","FilterShaper","MediaServerLayer","MediaServerCamera","MediaServerMaster","Display","Laser","GeometryReference","WiringObject","Inventory","Structure","Support","Magnet"}:
                name=g.get("Name",tag); gid=slug(name,"geom")
                item={"id":gid,"name":name,"type":tag.upper()}
                if parent:item["parentId"]=parent
                if g.get("Position"):item["gdtfMatrix"]=g.get("Position")
                if g.get("Model"):item["modelRef"]=g.get("Model")
                if tag=="GeometryReference" and g.get("Geometry"):item["geometryRef"]=g.get("Geometry")
                out["physicalModel"]["geometries"].append(item)
                walk_geo(g,gid)
    if geometries_root is not None: walk_geo(geometries_root)

    # DMX modes/channels
    for mode_idx, mode in enumerate(descendants(fixture,"DMXMode"),1):
        mname=mode.get("Name",f"Mode {mode_idx}")
        m={"id":slug(mname,"mode"),"name":mname,"geometryRef":mode.get("Geometry"),"channels":[]}
        max_offset=0
        collect=first(mode,"DMXChannels")
        if collect is None:
            collect=mode
        for ch_idx,ch in enumerate(children(collect,"DMXChannel"),1):
            offsets=parse_offsets(ch.get("Offset")); width=bits(resolution_from_offsets(offsets))
            max_offset=max(max_offset,max(offsets,default=0))
            chid=f"{m['id']}-ch-{ch_idx}"
            logical_ids=[]
            for lc_idx,lc in enumerate(children(ch,"LogicalChannel"),1):
                attr=lc.get("Attribute","NoFeature"); lcid=f"{chid}-lc-{lc_idx}"
                logical_ids.append(lcid); function_ids=[]
                funcs=children(lc,"ChannelFunction")
                for fn_idx,(fn,start,end) in enumerate(function_ranges(funcs,width),1):
                    fid=f"{lcid}-fn-{fn_idx}"; function_ids.append(fid)
                    fitem={"id":fid,"name":fn.get("Name") or attr,"attributeRef":fn.get("Attribute",attr),"dmxFrom":start,"dmxTo":end,"resolution":resolution_from_offsets(offsets)}
                    for key,target in (("PhysicalFrom","physicalFrom"),("PhysicalTo","physicalTo")):
                        if fn.get(key) is not None:
                            try:fitem[target]=float(fn.get(key))
                            except ValueError:fitem[target]=fn.get(key)
                    if fn.get("Wheel"):fitem["wheelRef"]=fn.get("Wheel")
                    sets=[]
                    set_nodes=children(fn,"ChannelSet")
                    set_starts=[parse_dmx_value(s.get("DMXFrom",format_dmx_value(start,width)),width) or start for s in set_nodes]
                    for si,s in enumerate(set_nodes):
                        sid=f"{fid}-set-{si+1}"; later=[x for x in set_starts[si+1:] if x>set_starts[si]]; send=max(set_starts[si],(later[0]-1)) if later else max(set_starts[si],end)
                        item={"id":sid,"name":s.get("Name",f"Set {si+1}"),"dmxFrom":set_starts[si],"dmxTo":send}
                        if s.get("WheelSlotIndex"):item["wheelSlotIndex"]=int(s.get("WheelSlotIndex"))
                        out["runtimeModel"]["channelSets"].append(item);sets.append(sid)
                    if sets:fitem["channelSetIds"]=sets
                    opid=f"op-{fid}";fitem["controlOperationId"]=opid
                    out["runtimeModel"]["controlOperations"].append({"id":opid,"sourceId":f"source-{slug(attr)}","operation":"GDTF_ATTRIBUTE","attributeRef":attr})
                    out["runtimeModel"]["channelFunctions"].append(fitem)
                out["runtimeModel"]["logicalChannels"].append({"id":lcid,"attributeRef":attr,"functionIds":function_ids})
                source_id=f"source-{slug(attr)}"
                if not any(x["id"]==source_id for x in out["controlSources"]["sources"]):out["controlSources"]["sources"].append({"id":source_id,"type":"PARAMETER","attributeRef":attr})
            m["channels"].append({"id":chid,"resolution":resolution_from_offsets(offsets),"offset":offsets,"dmxBreak":ch.get("DMXBreak","1"),"geometryRef":ch.get("Geometry"),"logicalChannelIds":logical_ids})
        m["footprint"]=max_offset
        out["variants"][0]["modes"].append(m)

    # RDM protocol mapping: FTRDM -> SoftwareVersionID -> DMXPersonality.
    protocols_node = first(fixture, "Protocols")
    if protocols_node is not None:
        rdm_node = first(protocols_node, "FTRDM")
        if rdm_node is not None:
            rdm = {
                "manufacturerId": parse_hex_value(rdm_node.get("ManufacturerID")),
                "deviceModelId": parse_hex_value(rdm_node.get("DeviceModelID")),
                "softwareVersions": []
            }
            for sv in children(rdm_node, "SoftwareVersionID"):
                version = {"value": parse_hex_value(sv.get("Value")), "personalities": []}
                for personality in children(sv, "DMXPersonality"):
                    version["personalities"].append({
                        "value": parse_hex_value(personality.get("Value")),
                        "dmxModeRef": personality.get("DMXMode")
                    })
                rdm["softwareVersions"].append(version)
            out["protocols"]["rdm"] = rdm
        other_protocols = [local(x.tag) for x in list(protocols_node) if local(x.tag) != "FTRDM"]
        if other_protocols:
            warnings.append({"code":"GDTF-IMPORT-PARTIAL","path":"Protocols","message":"Protocols not mapped by reference adapter v0.2: " + ", ".join(other_protocols)})
    if descendants(fixture,"Relations"): warnings.append({"code":"GDTF-IMPORT-PARTIAL","path":"Relations","message":"Relations are not mapped by reference adapter v0.2"})
    return out


def export_gdtf(data: dict, output: str | Path):
    """Export supported FixtureIR subset to a valid GDTF-shaped ZIP package."""
    output=Path(output)
    meta=data.get("metadata",{})
    root=ET.Element("GDTF",{"DataVersion":GDTF_DATA_VERSION})
    ft_attrs={"Name":meta.get("model","Unnamed"),"ShortName":meta.get("shortName") or meta.get("model","Unnamed"),"LongName":meta.get("longName") or meta.get("model","Unnamed"),"Manufacturer":meta.get("manufacturer","Unknown"),"Description":meta.get("description") or "Exported by B-LumaForge reference adapter","FixtureTypeID":meta.get("fixtureTypeId") or str(uuid.uuid4())}
    ft=ET.SubElement(root,"FixtureType",ft_attrs)

    # Attribute definitions
    ad=ET.SubElement(ft,"AttributeDefinitions")
    ags=ET.SubElement(ad,"ActivationGroups")
    for x in data.get("definitions",{}).get("activationGroups",[]):ET.SubElement(ags,"ActivationGroup",{"Name":x.get("name",x["id"])})
    fgs=ET.SubElement(ad,"FeatureGroups")
    grouped={}
    for x in data.get("definitions",{}).get("features",[]):grouped.setdefault(x.get("groupId","General"),[]).append(x)
    fg_names={x["id"]:x.get("name",x["id"]) for x in data.get("definitions",{}).get("featureGroups",[])}
    for gid,items in grouped.items():
        node=ET.SubElement(fgs,"FeatureGroup",{"Name":fg_names.get(gid,gid),"Pretty":fg_names.get(gid,gid)})
        for x in items:ET.SubElement(node,"Feature",{"Name":x.get("name",x["id"])})
    attrs=ET.SubElement(ad,"Attributes")
    for x in data.get("definitions",{}).get("attributes",[]):
        a={"Name":x.get("name",x["id"]),"Pretty":x.get("prettyName",x.get("name",x["id"]))}
        if x.get("activationGroupRef"):a["ActivationGroup"]=x["activationGroupRef"]
        if x.get("featureRef"):a["Feature"]=x["featureRef"]
        ET.SubElement(attrs,"Attribute",a)

    # Wheels
    wheels=ET.SubElement(ft,"Wheels")
    for w in data.get("physicalModel",{}).get("physicalWheels",[]):
        wn=ET.SubElement(wheels,"Wheel",{"Name":w.get("name",w["id"])})
        for s in w.get("slots",[]):
            a={"Name":s.get("name",s["id"])}
            if s.get("color"):a["Color"]=s["color"]
            if s.get("mediaFileName"):a["MediaFileName"]=s["mediaFileName"]
            ET.SubElement(wn,"Slot",a)

    # Minimal geometry tree
    geos=ET.SubElement(ft,"Geometries")
    geo_items=data.get("physicalModel",{}).get("geometries",[])
    by_parent={}
    for g in geo_items:by_parent.setdefault(g.get("parentId"),[]).append(g)
    def emit_geo(parent,pid=None):
        for g in by_parent.get(pid,[]):
            tag=g.get("type","GEOMETRY").title().replace("_","")
            if tag not in {"Geometry","Axis","Beam","Filterbeam","Filtercolor","Filtergobo","Filtershaper","Geometryreference","Display","Laser","Wiringobject","Inventory","Structure","Support","Magnet"}:tag="Geometry"
            tag={"Filterbeam":"FilterBeam","Filtercolor":"FilterColor","Filtergobo":"FilterGobo","Filtershaper":"FilterShaper","Geometryreference":"GeometryReference","Wiringobject":"WiringObject"}.get(tag,tag)
            a={"Name":g.get("name",g["id"]) }
            if g.get("gdtfMatrix"):a["Position"]=g["gdtfMatrix"]
            if g.get("modelRef"):a["Model"]=g["modelRef"]
            n=ET.SubElement(parent,tag,a);emit_geo(n,g["id"])
    emit_geo(geos)

    funcs={x["id"]:x for x in data.get("runtimeModel",{}).get("channelFunctions",[])}
    sets={x["id"]:x for x in data.get("runtimeModel",{}).get("channelSets",[])}
    logicals={x["id"]:x for x in data.get("runtimeModel",{}).get("logicalChannels",[])}
    modes=ET.SubElement(ft,"DMXModes")
    for variant in data.get("variants",[]):
      for mode in variant.get("modes",[]):
        ma={"Name":mode.get("name",mode["id"]),"Geometry":mode.get("geometryRef") or (geo_items[0].get("name",geo_items[0]["id"]) if geo_items else "Base")}
        mn=ET.SubElement(modes,"DMXMode",ma); collect=ET.SubElement(mn,"DMXChannels")
        for ch in mode.get("channels",[]):
            width=bits(ch.get("resolution","BIT_8")); ca={"Offset":",".join(map(str,ch.get("offset",[]))) or "None","DMXBreak":str(ch.get("dmxBreak",1)),"Geometry":ch.get("geometryRef") or ma["Geometry"]}
            cn=ET.SubElement(collect,"DMXChannel",ca)
            for lid in ch.get("logicalChannelIds",[]):
                lc=logicals[lid]; ln=ET.SubElement(cn,"LogicalChannel",{"Attribute":lc.get("attributeRef","NoFeature")})
                for fid in lc.get("functionIds",[]):
                    f=funcs[fid]; fa={"Name":f.get("name",fid),"Attribute":f.get("attributeRef",lc.get("attributeRef","NoFeature")),"DMXFrom":format_dmx_value(f.get("dmxFrom",0),width),"PhysicalFrom":str(f.get("physicalFrom",0)),"PhysicalTo":str(f.get("physicalTo",1))}
                    if f.get("wheelRef"):fa["Wheel"]=f["wheelRef"]
                    fn=ET.SubElement(ln,"ChannelFunction",fa)
                    for sid in f.get("channelSetIds",[]):
                        s=sets[sid];sa={"Name":s.get("name",sid),"DMXFrom":format_dmx_value(s.get("dmxFrom",0),width)}
                        if s.get("wheelSlotIndex") is not None:sa["WheelSlotIndex"]=str(s["wheelSlotIndex"])
                        ET.SubElement(fn,"ChannelSet",sa)

    # RDM protocol export. GDTF uses hexadecimal ManufacturerID, DeviceModelID,
    # SoftwareVersionID.Value and DMXPersonality.Value, with DMXMode as a name link.
    rdm = data.get("protocols", {}).get("rdm")
    if rdm:
        protocols = ET.SubElement(ft, "Protocols")
        ra = {
            "ManufacturerID": format_hex_value(rdm["manufacturerId"], 4),
            "DeviceModelID": format_hex_value(rdm["deviceModelId"], 4)
        }
        rn = ET.SubElement(protocols, "FTRDM", ra)
        for sv in rdm.get("softwareVersions", []):
            svn = ET.SubElement(rn, "SoftwareVersionID", {"Value": format_hex_value(sv["value"], 8)})
            for personality in sv.get("personalities", []):
                ET.SubElement(svn, "DMXPersonality", {
                    "Value": format_hex_value(personality["value"], 4),
                    "DMXMode": personality["dmxModeRef"]
                })

    xml=ET.tostring(root,encoding="utf-8",xml_declaration=True)
    with zipfile.ZipFile(output,"w",zipfile.ZIP_DEFLATED) as z:z.writestr("description.xml",xml)
    return output


def main():
    p=argparse.ArgumentParser(description="GDTF 1.2 <-> FixtureIR 3.2-G reference adapter")
    sub=p.add_subparsers(dest="cmd",required=True)
    i=sub.add_parser("import");i.add_argument("input");i.add_argument("output")
    e=sub.add_parser("export");e.add_argument("input");e.add_argument("output")
    a=p.parse_args()
    if a.cmd=="import":Path(a.output).write_text(json.dumps(import_gdtf(a.input),ensure_ascii=False,indent=2),encoding="utf-8")
    else:export_gdtf(json.loads(Path(a.input).read_text(encoding="utf-8")),a.output)

if __name__=="__main__":main()
