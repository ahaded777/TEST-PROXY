"""Create an independent, safe Roblox SLIM test place; never replaces an existing game."""
import argparse
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent


def item(parent, kind, name, referent):
    node=ET.SubElement(parent,'Item',{'class':kind,'referent':referent})
    props=ET.SubElement(node,'Properties')
    ET.SubElement(props,'string',{'name':'Name'}).text=name
    return node,props


def value(props, kind, name, value):
    ET.SubElement(props,kind,{'name':name}).text=str(value).lower() if isinstance(value,bool) else str(value)


def vector(props, name, values):
    node=ET.SubElement(props,'Vector3',{'name':name})
    for axis,number in zip('XYZ',values):ET.SubElement(node,axis).text=str(number)


def color(props, name, values):
    node=ET.SubElement(props,'Color3',{'name':name})
    for axis,number in zip('RGB',values):ET.SubElement(node,axis).text=str(number/255)


def part(parent, name, ref, position, size, tint, *, kind='Part', angle=0):
    node,props=item(parent,kind,name,ref)
    value(props,'bool','Anchored',True)
    vector(props,'size',size)
    color(props,'Color',tint)
    frame=ET.SubElement(props,'CoordinateFrame',{'name':'CFrame'})
    c,s=math.cos(angle),math.sin(angle)
    rotation=[1,0,0,0,c,-s,0,s,c]
    for key,number in zip(['X','Y','Z']+[f'R{r}{c}' for r in range(3) for c in range(3)],list(position)+rotation):
        ET.SubElement(frame,key).text=str(number)
    if kind=='SpawnLocation':
        value(props,'bool','Neutral',True);value(props,'int','Duration',0)
    return node


def build(output):
    root=ET.Element('roblox',{'version':'4'})
    for text in ('null','nil'):ET.SubElement(root,'External').text=text
    world,props=item(root,'Workspace','Workspace','WORLD')
    value(props,'bool','StreamingEnabled',True)
    value(props,'token','EnableSLIMAvatars',2)
    value(props,'token','ModelStreamingBehavior',2)
    value(props,'int','StreamingMinRadius',64)
    value(props,'int','StreamingTargetRadius',128)
    value(props,'float','FallenPartsDestroyHeight',-500)
    part(world,'SafeFloor','FLOOR',(800,-2,0),(2400,4,320),(90,104,117))
    part(world,'SpawnLocation','SPAWN',(0,.25,0),(12,.5,12),(66,201,176),kind='SpawnLocation')
    for index,distance in enumerate((0,64,256,768,1536)):
        marker=part(world,f'Station_{distance}',f'STATION{index}',(distance,.12,0),(40,.24,48),(31+index*16,100+index*18,147+index*12))
        sign,sp=item(marker,'SurfaceGui','StationLabel',f'SIGN{index}')
        value(sp,'token','Face',1)
        label,lp=item(sign,'TextLabel','Label',f'LABEL{index}')
        size=ET.SubElement(lp,'UDim2',{'name':'Size'})
        for tag,v in [('XS',1),('XO',0),('YS',1),('YO',0)]:ET.SubElement(size,tag).text=str(v)
        value(lp,'float','BackgroundTransparency',1);value(lp,'bool','TextScaled',True)
        value(lp,'string','Text',f'{distance} STUDS');color(lp,'TextColor3',(245,250,255))
        model,mp=item(world,'Model',f'SLIM_Landmark_{distance}',f'LANDMARK{index}')
        value(mp,'token','LevelOfDetail',4)
        part(model,'Tower',f'TOWER{index}',(distance,14,100),(14,28,14),(80,184,175))
        part(model,'Top',f'TOP{index}',(distance,29,100),(22,2,22),(228,191,96))
    for index,height in enumerate((1,2,3,4,5)):
        part(world,f'JumpStep{index}',f'STEP{index}',(index*10-20,height/2,-50),(8,height,8),(128,151,174))
    part(world,'MovementRamp','RAMP',(0,4,55),(28,1,36),(126,145,173),angle=math.radians(12))
    part(world,'BalanceBeam','BEAM',(48,2,55),(48,4,3),(173,149,113))
    light,lp=item(root,'Lighting','Lighting','LIGHT')
    value(lp,'float','ClockTime',14);value(lp,'float','Brightness',2)
    color(lp,'Ambient',(135,143,155));color(lp,'OutdoorAmbient',(135,143,155))
    storage,_=item(root,'ReplicatedStorage','ReplicatedStorage','STORAGE')
    item(storage,'RemoteEvent','AvatarLabCommand','COMMAND')
    service,_=item(root,'ServerScriptService','ServerScriptService','SERVER')
    server,sp=item(service,'Script','AvatarSlimLab','SERVER_SCRIPT')
    value(sp,'ProtectedString','Source',(ROOT/'studio/AvatarSlimLab.server.luau').read_text(encoding='utf-8'))
    value(sp,'bool','Disabled',False)
    starter,starter_props=item(root,'StarterPlayer','StarterPlayer','STARTER')
    # Confirmed as loadable/savable GameAvatarType in this Studio API dump.
    value(starter_props,'token','GameSettingsAvatar',1)
    scripts,_=item(starter,'StarterPlayerScripts','StarterPlayerScripts','CLIENTS')
    client,cp=item(scripts,'LocalScript','AvatarSlimLab','CLIENT_SCRIPT')
    value(cp,'ProtectedString','Source',(ROOT/'studio/AvatarSlimLab.client.luau').read_text(encoding='utf-8'))
    value(cp,'bool','Disabled',False)
    item(root,'StarterPack','StarterPack','PACK')
    players,pp=item(root,'Players','Players','PLAYERS')
    value(pp,'bool','CharacterAutoLoads',True)
    dest=Path(output).resolve();dest.parent.mkdir(parents=True,exist_ok=True)
    ET.indent(root)
    ET.ElementTree(root).write(dest,encoding='utf-8',xml_declaration=True)
    manifest={'place_file':str(dest),'streaming_enabled':True,'enable_slim_avatars':'Enabled',
              'required_avatar_type':'R15','model_streaming_behavior':'Improved','no_combat':True,
              'avatar_appearance_overridden':False,'published':False,'cloud_slim_verified':False,
              'stations_studs':[0,64,256,768,1536]}
    dest.with_suffix('.manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'diagnostics/slim-avatar-lab/AvatarSlimLab.rbxlx')
    args=parser.parse_args();print(json.dumps(build(args.output),indent=2))
