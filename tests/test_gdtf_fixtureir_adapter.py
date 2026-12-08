import json, zipfile
from pathlib import Path
from blumaforge.adapters.gdtf.adapter import import_gdtf, export_gdtf

SAMPLE='''<?xml version="1.0" encoding="UTF-8"?>
<GDTF DataVersion="1.2"><FixtureType Name="DemoSpot" ShortName="Demo" LongName="Demo Spot" Manufacturer="Demo" Description="test" FixtureTypeID="11111111-1111-1111-1111-111111111111">
<AttributeDefinitions><ActivationGroups><ActivationGroup Name="Position"/></ActivationGroups><FeatureGroups><FeatureGroup Name="Position" Pretty="Position"><Feature Name="Position"/></FeatureGroup></FeatureGroups><Attributes><Attribute Name="Pan" Pretty="Pan" ActivationGroup="Position" Feature="Position.Position"/></Attributes></AttributeDefinitions>
<Wheels><Wheel Name="Color"><Slot Name="Open"/><Slot Name="Red" Color="0.64,0.33,100"/></Wheel></Wheels>
<Geometries><Geometry Name="Base"><Axis Name="Yoke"><Beam Name="Beam"/></Axis></Geometry></Geometries>
<DMXModes><DMXMode Name="Standard" Geometry="Base"><DMXChannels><DMXChannel Offset="1,2" DMXBreak="1" Geometry="Yoke"><LogicalChannel Attribute="Pan"><ChannelFunction Name="Pan" Attribute="Pan" DMXFrom="0/2" PhysicalFrom="-270" PhysicalTo="270"><ChannelSet Name="Left" DMXFrom="0/2"/><ChannelSet Name="Right" DMXFrom="32768/2"/></ChannelFunction></LogicalChannel></DMXChannel></DMXChannels></DMXMode></DMXModes>
<Protocols><FTRDM ManufacturerID="0x4D41" DeviceModelID="0x1234"><SoftwareVersionID Value="0x00020001"><DMXPersonality Value="0x0001" DMXMode="Standard"/></SoftwareVersionID></FTRDM></Protocols>
</FixtureType></GDTF>'''

def make_gdtf(tmp_path):
    p=tmp_path/'demo.gdtf'
    with zipfile.ZipFile(p,'w') as z:z.writestr('description.xml',SAMPLE);z.writestr('wheels/red.png',b'x')
    return p

def test_import_metadata_and_16bit(tmp_path):
    ir=import_gdtf(make_gdtf(tmp_path))
    assert ir['metadata']['manufacturer']=='Demo'
    mode=ir['variants'][0]['modes'][0]
    assert mode['footprint']==2
    assert mode['channels'][0]['resolution']=='BIT_16'
    fn=ir['runtimeModel']['channelFunctions'][0]
    assert (fn['dmxFrom'],fn['dmxTo'])==(0,65535)

def test_wheels_and_geometry(tmp_path):
    ir=import_gdtf(make_gdtf(tmp_path))
    assert len(ir['physicalModel']['physicalWheels'][0]['slots'])==2
    assert [g['type'] for g in ir['physicalModel']['geometries']]==['GEOMETRY','AXIS','BEAM']

def test_roundtrip_supported_subset(tmp_path):
    ir1=import_gdtf(make_gdtf(tmp_path))
    p=tmp_path/'out.gdtf';export_gdtf(ir1,p)
    assert zipfile.is_zipfile(p)
    ir2=import_gdtf(p)
    assert ir2['metadata']['manufacturer']==ir1['metadata']['manufacturer']
    assert ir2['variants'][0]['modes'][0]['channels'][0]['offset']==[1,2]
    assert ir2['runtimeModel']['channelFunctions'][0]['dmxFrom']==0


def test_rdm_import(tmp_path):
    ir=import_gdtf(make_gdtf(tmp_path))
    rdm=ir["protocols"]["rdm"]
    assert rdm["manufacturerId"] == 0x4D41
    assert rdm["deviceModelId"] == 0x1234
    assert rdm["softwareVersions"][0]["value"] == 0x00020001
    assert rdm["softwareVersions"][0]["personalities"][0] == {"value": 1, "dmxModeRef": "Standard"}

def test_rdm_roundtrip(tmp_path):
    ir1=import_gdtf(make_gdtf(tmp_path))
    p=tmp_path/"rdm-roundtrip.gdtf"
    export_gdtf(ir1,p)
    ir2=import_gdtf(p)
    assert ir2["protocols"]["rdm"] == ir1["protocols"]["rdm"]
