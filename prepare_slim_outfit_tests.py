"""Package the active account's problem outfits for its own Studio test place."""
import argparse
import json
import time
from pathlib import Path
import xml.etree.ElementTree as ET

from avatar_model import canonical,fingerprint
from studio_avatar_fixture import fixture

ROOT=Path(__file__).resolve().parent


def prepare(state,target,output,local_copy=False,rig='R15'):
    if rig not in ('R6','R15'):raise ValueError('Unknown outfit test rig')
    if rig=='R6' and not local_copy:raise ValueError('R6 comparison requires an isolated local copy')
    owner=state['activeUserId']
    if target.get('creatorType')!='User' or target.get('creatorId')!=owner or target.get('studioUserId')!=owner:
        raise ValueError('The active account must own the Studio test place')
    seen=set();cases=[]
    candidates=[('Black Armor / Horns / Wings',state['localAvatars'][str(owner)])]
    candidates.extend((row['name'],row['avatarModel']) for row in state.get('localOutfits',{}).get(str(owner),{}).values())
    for name,model in candidates:
        model=canonical(model);identity=fingerprint(model)
        if identity in seen:continue
        seen.add(identity)
        description=fixture(model,'owned_studio_player_test',ROOT/'diagnostics/avatar-models')['cases'][0]['description']
        cases.append({'name':name,'fingerprint':identity,'description':description,'assetCount':len(model.get('assets',[]))})
    spec={'ownerId':owner,'placeId':target['placeId'],'universeId':target['universeId'],'cases':cases,
          'scope':'StudioPlayerOutfitTest','proxyTransportVerified':False,'accountAvatarSaved':False,'rigType':rig}
    root=ET.Element('roblox',{'version':'4'})
    model=ET.SubElement(root,'Item',{'class':'Model','referent':'TESTS'})
    props=ET.SubElement(model,'Properties');ET.SubElement(props,'string',{'name':'Name'}).text='TemporaryOutfitMotionTests'
    for kind,name,source in [('Script','RunTests',(ROOT/'studio/OutfitMotionTest.server.luau').read_text()),
                             ('LocalScript','Probe',(ROOT/'studio/OutfitMotionProbe.client.luau').read_text()),
                             ('StringValue','Cases',json.dumps(spec,separators=(',',':')))]:
        node=ET.SubElement(model,'Item',{'class':kind,'referent':name})
        props=ET.SubElement(node,'Properties');ET.SubElement(props,'string',{'name':'Name'}).text=name
        ET.SubElement(props,'string' if kind=='StringValue' else 'ProtectedString',{'name':'Value' if kind=='StringValue' else 'Source'}).text=source
        if kind!='StringValue':ET.SubElement(props,'bool',{'name':'Disabled'}).text='false'
    dest=Path(output).resolve();dest.parent.mkdir(parents=True,exist_ok=True)
    ET.ElementTree(root).write(dest,encoding='utf-8',xml_declaration=True)
    dest.with_suffix('.cases.json').write_text(json.dumps(spec,indent=2)+'\n')
    from prepare_owned_game_preview import literal
    run_spec={**spec,'autoEnd':True,'runId':str(time.time_ns()),'allowLocalCopy':bool(local_copy)}
    initializer='''local http=game:GetService("HttpService")
local spec=http:JSONDecode(__SPEC__)
assert(game:GetService("RunService"):IsStudio(),"Studio required")
local localCopy=spec.allowLocalCopy and game.PlaceId==0 and game.GameId==0
assert(localCopy or (game.PlaceId==spec.placeId and game.GameId==spec.universeId),"Wrong test place")
assert(localCopy or (game.CreatorType==Enum.CreatorType.User and game.CreatorId==spec.ownerId),"Wrong creator")
assert(game:GetService("StudioService"):GetUserId()==spec.ownerId,"Wrong Studio account")
if spec.rigType=="R6" then
    assert(localCopy,"R6 comparison must remain local")
    local rules=Instance.new("AvatarRules");rules.Name="R6ComparisonRules"
    local body=Instance.new("AvatarBodyRules");body.AvatarType=Enum.GameAvatarType.R6;body.Parent=rules
    rules.Parent=game:GetService("StarterPlayer")
    game:GetService("StarterPlayer").PlaceAvatarRules=rules
    local prototype=game:GetService("Players"):CreateHumanoidModelFromDescriptionAsync(Instance.new("HumanoidDescription"),Enum.HumanoidRigType.R6)
    assert(prototype:FindFirstChildOfClass("Humanoid").RigType==Enum.HumanoidRigType.R6,"R6 prototype failed")
    prototype.Name="StarterCharacter";prototype.Parent=game:GetService("StarterPlayer")
end
local testing=game:GetService("StudioTestService")
local readyUntil=os.clock()+30
repeat task.wait(.2) until testing.EditModeActive or os.clock()>readyUntil
assert(testing.EditModeActive,"Studio did not enter edit mode")
task.wait(2)
local model=Instance.new("Model");model.Name="TemporaryOutfitMotionTests"
local cases=Instance.new("StringValue");cases.Name="Cases";cases.Value=http:JSONEncode(spec);cases.Parent=model
local probe=Instance.new("LocalScript");probe.Name="Probe";probe.Source=__PROBE__;probe.Parent=model
local server=Instance.new("Script");server.Name="RunTests";server.Source=__SERVER__;server.Parent=model
model.Parent=workspace
print("OUTFIT_SUITE_START "..http:JSONEncode({runId=spec.runId,placeId=game.PlaceId,cases=#spec.cases}))
local ok,result=pcall(function()return testing:ExecutePlayModeAsync({suite="OutfitMotion",runId=spec.runId})end)
model:Destroy()
print("OUTFIT_SUITE_END "..http:JSONEncode({ok=ok,result=result,runId=spec.runId}))
'''
    initializer=initializer.replace('__SPEC__',literal(json.dumps(run_spec,separators=(',',':')))).replace(
        '__PROBE__',literal((ROOT/'studio/OutfitMotionProbe.client.luau').read_text())).replace(
        '__SERVER__',literal((ROOT/'studio/OutfitMotionTest.server.luau').read_text()))
    dest.with_name('RunOutfitTestsCLI.luau').write_text(initializer,encoding='utf-8')
    return {'package':str(dest),'cases':[{'name':c['name'],'assets':c['assetCount'],'unsupported':c['description']['unsupported']} for c in cases]}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'diagnostics/slim-avatar-lab/OutfitMotionTests.rbxmx')
    parser.add_argument('--local-copy',action='store_true',help='Use an isolated copy of the owned lab; does not verify cloud SLIM')
    parser.add_argument('--rig',choices=('R6','R15'),default='R15')
    args=parser.parse_args()
    state=json.loads((ROOT/'diagnostics/local-inventory.json').read_text())
    target=json.loads((ROOT/'diagnostics/slim-avatar-lab/target.json').read_text())
    print(json.dumps(prepare(state,target,args.output,args.local_copy,args.rig),indent=2))
