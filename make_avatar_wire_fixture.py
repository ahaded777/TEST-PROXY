"""Create a local Studio-only server avatar test; never publishes a place."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

root=Path(__file__).parent
state=json.loads((root/'diagnostics/local-inventory.json').read_text(encoding='utf8'))
avatar=state.get('localAvatars',{}).get(str(state.get('activeUserId')))
if not avatar:raise ValueError('No selected local avatar')
selected=[]
for asset in avatar.get('assets',[]):
    kind=asset.get('assetType',{})
    kind=kind.get('id') if isinstance(kind,dict) else kind
    if kind in (2,11,12,17,18,27,28,29,30,31,79):selected.append({'id':asset['id'],'type':kind})
payload=json.dumps({'assets':selected,'scales':avatar.get('scales',{}),'colors':avatar.get('bodyColors',{})},separators=(',',':'))
source='''-- LOCAL DIAGNOSTIC PLACE. No proxy injection, publishing, or real purchases.
local Players = game:GetService("Players")
local HttpService = game:GetService("HttpService")
local selection = HttpService:JSONDecode([==[PAYLOAD]==])
local names = {[2]="GraphicTShirt", [11]="Shirt", [12]="Pants", [17]="Head", [18]="Face",
    [27]="Torso", [28]="RightArm", [29]="LeftArm", [30]="LeftLeg", [31]="RightLeg", [79]="Head"}
local scales = {height="HeightScale", width="WidthScale", depth="DepthScale", head="HeadScale",
    proportion="ProportionScale", bodyType="BodyTypeScale"}
local colors = {headColor="HeadColor", torsoColor="TorsoColor", leftArmColor="LeftArmColor",
    rightArmColor="RightArmColor", leftLegColor="LeftLegColor", rightLegColor="RightLegColor"}
local function run(character)
    local humanoid = character:WaitForChild("Humanoid", 15)
    if not humanoid then return end
    task.wait(6)
    print("XMODZ TEST STAGE 1: real server-applied classic clothes")
    local description = humanoid:GetAppliedDescription()
    for _, item in ipairs(selection.assets) do
        if item.type == 2 or item.type == 11 or item.type == 12 then description[names[item.type]] = item.id end
    end
    local ok, err = pcall(function() humanoid:ApplyDescriptionAsync(description) end)
    if not ok then warn("XMODZ CLOTHING FAILED: " .. tostring(err)); return end
    task.wait(8)
    if not character.Parent then return end
    print("XMODZ TEST STAGE 2: real server-applied body parts, scales and colors")
    description = humanoid:GetAppliedDescription()
    for _, item in ipairs(selection.assets) do
        if item.type == 17 or item.type == 79 or item.type >= 27 and item.type <= 31 then
            description[names[item.type]] = item.id
        end
    end
    for name, value in pairs(selection.scales) do
        if scales[name] and tonumber(value) then description[scales[name]] = tonumber(value) end
    end
    for name, value in pairs(selection.colors) do
        if colors[name] and type(value) == "string" then description[colors[name]] = Color3.fromHex(value) end
    end
    ok, err = pcall(function() humanoid:ApplyDescriptionAsync(description) end)
    if not ok then warn("XMODZ BODY FAILED: " .. tostring(err)); return end
    print("XMODZ TEST COMPLETE: server appearance applied. This does not validate proxy serialization.")
end
local function added(player)
    player.CharacterAdded:Connect(function(character) task.spawn(run, character) end)
    if player.Character then task.spawn(run, player.Character) end
end
Players.PlayerAdded:Connect(added)
for _, player in ipairs(Players:GetPlayers()) do added(player) end
'''.replace('PAYLOAD',payload)
place=ET.Element('roblox',{'version':'4'})
def item(parent,cls,name,ref):
    obj=ET.SubElement(parent,'Item',{'class':cls,'referent':ref});props=ET.SubElement(obj,'Properties')
    ET.SubElement(props,'string',{'name':'Name'}).text=name
    return obj,props
workspace,_=item(place,'Workspace','Workspace','RBX0')
ground,props=item(workspace,'Part','Baseplate','RBX1')
ET.SubElement(props,'bool',{'name':'Anchored'}).text='true'
size=ET.SubElement(props,'Vector3',{'name':'size'})
for name,value in [('X','512'),('Y','1'),('Z','512')]:ET.SubElement(size,name).text=value
position=ET.SubElement(props,'CoordinateFrame',{'name':'CFrame'})
for name,value in [('X','0'),('Y','-0.5'),('Z','0')]+[(f'R{r}{c}','1' if r==c else '0') for r in range(3) for c in range(3)]:ET.SubElement(position,name).text=value
service,_=item(place,'ServerScriptService','ServerScriptService','RBX2')
script,props=item(service,'Script','AvatarReplicationTest','RBX3')
ET.SubElement(props,'ProtectedString',{'name':'Source'}).text=source
out=root/'diagnostics/avatar-wire-test';out.mkdir(exist_ok=True)
(out/'AvatarReplicationTest.server.lua').write_text(source,encoding='utf8')
ET.ElementTree(place).write(out/'AvatarReplicationTest.rbxlx',encoding='utf-8',xml_declaration=True)
print('Prepared local Studio fixture for',len(selected),'selected body/clothing assets.')
print('No place was published or launched.')
