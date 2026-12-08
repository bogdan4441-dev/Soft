"""Synthetic golden corpus: tiny hand-written GDTF packages (no proprietary fixture data)."""
from __future__ import annotations

import zipfile
from pathlib import Path

HEAD = '<?xml version="1.0" encoding="UTF-8"?><GDTF DataVersion="1.2"><FixtureType Name="{name}" ShortName="{name}" LongName="{name}" Manufacturer="Synthetic" Description="golden" FixtureTypeID="{uid}">'
ATTRS = ('<AttributeDefinitions><ActivationGroups/><FeatureGroups><FeatureGroup Name="G" Pretty="G"><Feature Name="F"/></FeatureGroup></FeatureGroups>'
         '<Attributes>{attrs}</Attributes></AttributeDefinitions>')
TAIL = "</FixtureType></GDTF>"


def _attr(n):
    return f'<Attribute Name="{n}" Pretty="{n}" Feature="G.F"/>'


def _ch(offset, attr, extra="", fn_to=None):
    return (f'<DMXChannel Offset="{offset}" DMXBreak="1" Geometry="Body"><LogicalChannel Attribute="{attr}">'
            f'<ChannelFunction Name="{attr}" Attribute="{attr}" DMXFrom="0/{len(str(offset).split(","))}" {extra}/></LogicalChannel></DMXChannel>')


def _build(name, uid, attrs, modes, extra_body="", protocols=""):
    return (HEAD.format(name=name, uid=uid) + ATTRS.format(attrs="".join(_attr(a) for a in attrs)) + extra_body +
            '<Geometries><Geometry Name="Body"/></Geometries><DMXModes>' + modes + "</DMXModes>" + protocols + TAIL)


def dimmer():
    return _build("SynthDimmer", "00000000-0000-0000-0000-000000000001", ["Dimmer"],
                  '<DMXMode Name="1ch" Geometry="Body"><DMXChannels>' + _ch("1", "Dimmer") + "</DMXChannels></DMXMode>")


def rgb():
    chans = "".join(_ch(str(i), a) for i, a in enumerate(["ColorAdd_R", "ColorAdd_G", "ColorAdd_B"], 1))
    return _build("SynthRGB", "00000000-0000-0000-0000-000000000002", ["ColorAdd_R", "ColorAdd_G", "ColorAdd_B"],
                  '<DMXMode Name="RGB" Geometry="Body"><DMXChannels>' + chans + "</DMXChannels></DMXMode>")


def mover_rdm():
    chans = _ch("1,2", "Pan", 'PhysicalFrom="-270" PhysicalTo="270"') + _ch("3,4", "Tilt", 'PhysicalFrom="-135" PhysicalTo="135"')
    prot = ('<Protocols><FTRDM ManufacturerID="0x7FF0" DeviceModelID="0x0042"><SoftwareVersionID Value="0x00010002">'
            '<DMXPersonality Value="0x0001" DMXMode="Mover"/></SoftwareVersionID></FTRDM></Protocols>')
    return _build("SynthMover", "00000000-0000-0000-0000-000000000003", ["Pan", "Tilt"],
                  '<DMXMode Name="Mover" Geometry="Body"><DMXChannels>' + chans + "</DMXChannels></DMXMode>", protocols=prot)


def multi_mode():
    m1 = '<DMXMode Name="Basic" Geometry="Body"><DMXChannels>' + _ch("1", "Dimmer") + "</DMXChannels></DMXMode>"
    m2 = '<DMXMode Name="Extended" Geometry="Body"><DMXChannels>' + _ch("1", "Dimmer") + _ch("2", "Zoom") + "</DMXChannels></DMXMode>"
    return _build("SynthMulti", "00000000-0000-0000-0000-000000000004", ["Dimmer", "Zoom"], m1 + m2)


def broken_overlap():
    """Two channels on the same address -> DMX-001 ERROR."""
    chans = _ch("1", "Dimmer") + _ch("1", "Zoom")
    return _build("SynthBroken", "00000000-0000-0000-0000-000000000005", ["Dimmer", "Zoom"],
                  '<DMXMode Name="Bad" Geometry="Body"><DMXChannels>' + chans + "</DMXChannels></DMXMode>")


CORPUS = {"dimmer": dimmer, "rgb": rgb, "mover_rdm": mover_rdm, "multi_mode": multi_mode, "broken_overlap": broken_overlap}


def write_gdtf(directory: Path, key: str) -> Path:
    p = Path(directory) / f"{key}.gdtf"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("description.xml", CORPUS[key]())
    return p
