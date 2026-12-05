-- Explicit Studio-only comparison. This does not validate the packet proxy.
local RunService = game:GetService("RunService")
if not RunService:IsStudio() then return end
local Players = game:GetService("Players")
local Storage = game:GetService("ReplicatedStorage")
local HttpService = game:GetService("HttpService")
local ContentProvider = game:GetService("ContentProvider")
local spec = HttpService:JSONDecode(script.Parent.Cases.Value)
local localCopy=spec.allowLocalCopy and game.PlaceId==0 and game.GameId==0
assert(localCopy or (game.PlaceId == spec.placeId and game.GameId == spec.universeId),"Wrong test place")
assert(localCopy or (game.CreatorType == Enum.CreatorType.User and game.CreatorId == spec.ownerId),"Wrong owner")
if Storage:FindFirstChild("OutfitMotionActiveRun") then return end
local lock=Instance.new("StringValue");lock.Name="OutfitMotionActiveRun";lock.Value=spec.runId or "manual";lock.Parent=Storage
local function emit(kind,data)
    data.kind=kind
    data.runId=spec.runId
    data.scope="StudioPlayerOutfitTest"
    data.proxyTransportVerified=false
    data.accountAvatarSaved=false
    print("OUTFIT_MOTION_TEST "..HttpService:JSONEncode(data))
end
local ended=false
if spec.autoEnd then
    task.delay(360,function()
        if not ended then
            emit("timeout",{complete=false})
            game:GetService("StudioTestService"):EndTest({complete=false,reason="Outfit suite timed out"})
        end
    end)
end
local player
local deadline = os.clock()+45
repeat
    for _,candidate in Players:GetPlayers() do
        if candidate.UserId == spec.ownerId then player=candidate;break end
    end
    if not player then task.wait(.2) end
until player or os.clock()>deadline
assert(player,"The owning player did not enter the Studio test")

local remote = Instance.new("RemoteEvent")
remote.Name="OutfitMotionProbe_"..HttpService:GenerateGUID(false)
remote.Parent=Storage
local ready=false
local replies={}
remote.OnServerEvent:Connect(function(actor,kind,data)
    if actor~=player then return end
    if kind=="ready" then ready=true end
    if kind=="sample" and type(data)=="table" and type(data.tag)=="string" then replies[data.tag]=data end
end)
local gui=Instance.new("ScreenGui")
gui.Name="OutfitMotionProbe"
gui.ResetOnSpawn=false
gui:SetAttribute("ControlName",remote.Name)
local probe=script.Parent.Probe:Clone()
probe.Parent=gui
gui.Parent=player:WaitForChild("PlayerGui")
deadline=os.clock()+20
repeat task.wait(.1) until ready or os.clock()>deadline
assert(ready,"Studio client probe did not start")

local function description(data)
    local desc=Instance.new("HumanoidDescription")
    for key,value in data.properties do desc[key]=value end
    for key,rgb in data.colors do desc[key]=Color3.fromRGB(rgb[1],rgb[2],rgb[3]) end
    local accessories={}
    for _,entry in data.accessories do
        local accessory=table.clone(entry)
        accessory.AccessoryType=Enum.AccessoryType[accessory.AccessoryType]
        table.insert(accessories,accessory)
    end
    desc:SetAccessories(accessories,true)
    return desc
end
local serial=0
local function sample(title,phase,duration)
    serial+=1
    local tag=tostring(serial)
    remote:FireClient(player,"sample",{tag=tag,title=title,phase=phase,duration=duration,character=player.Character})
    local untilTime=os.clock()+duration+15
    repeat task.wait(.1) until replies[tag] or os.clock()>untilTime
    local result=replies[tag] or {error="Client sample timed out",phase=phase}
    replies[tag]=nil
    return result
end
local function spawn(desc)
    local previous=player.Character
    player:LoadCharacterWithHumanoidDescriptionAsync(desc)
    local character=player.Character
    assert(character and character~=previous,"No new player character")
    local untilTime=os.clock()+20
    while not player:HasAppearanceLoaded() and os.clock()<untilTime do task.wait(.1) end
    assert(player:HasAppearanceLoaded(),"Appearance did not finish loading")
    character:PivotTo(CFrame.new(0,5,0))
    local failures={}
    local complete=false
    task.spawn(function()
        pcall(function()
            ContentProvider:PreloadAsync(character:GetDescendants(),function(asset,status)
                if status~=Enum.AssetFetchStatus.Success then table.insert(failures,{asset=asset,status=status.Name}) end
            end)
        end)
        complete=true
    end)
    untilTime=os.clock()+15
    repeat task.wait(.2) until complete or os.clock()>untilTime
    return character,failures,complete
end
local outcomes={}
for index,case in spec.cases do
    remote:FireClient(player,"status",string.format("Loading %d/%d: %s",index,#spec.cases,case.name))
    emit("case_start",{index=index,name=case.name,expectedAssets=case.assetCount})
    local ok,result=pcall(function()
        assert(#case.description.unsupported==0,"Unsupported description metadata")
        local desc=description(case.description)
        local character,failedAssets,preloadComplete=spawn(desc)
        local humanoid=character:FindFirstChildOfClass("Humanoid")
        assert(humanoid and humanoid.RigType==Enum.HumanoidRigType.R15,"Expected R15 player")
        local applied=humanoid:GetAppliedDescription()
        local appliedIds={}
        for _,accessory in applied:GetAccessories(true) do appliedIds[tostring(accessory.AssetId)]=true end
        local missing={}
        for _,accessory in case.description.accessories do
            if not appliedIds[tostring(accessory.AssetId)] then table.insert(missing,accessory.AssetId) end
        end
        local phases={sample(case.name,"idle",1.5),sample(case.name,"run",2.5),sample(case.name,"jump",2)}
        if index==1 then table.insert(phases,sample(case.name,"sit",1.5)) end
        local expectedAccessories=#case.description.accessories
        local passed=#missing==0 and preloadComplete and #failedAssets==0
        local conclusive=true
        for _,phase in phases do
            passed=passed and phase.error==nil and phase.characterStable and phase.accessories==expectedAccessories and #phase.wrongParent==0
            if not phase.verifiedSamples or phase.verifiedSamples==0 or #phase.unverified>0 then conclusive=false end
            if phase.maxJointError and phase.maxJointError>.15 then passed=false end
            if phase.maxSocketError and phase.maxSocketError>.3 then passed=false end
            if phase.phase=="run" and (not phase.movementDistance or phase.movementDistance<1) then passed=false end
            if phase.phase=="jump" and (not phase.verticalGain or phase.verticalGain<1) then passed=false end
        end
        return {name=case.name,index=index,expectedAssets=case.assetCount,expectedAccessories=expectedAccessories,
            missingDescriptionAccessories=missing,preloadComplete=preloadComplete,failedAssets=failedAssets,
            phases=phases,structuralPass=passed,passed=passed and conclusive,socketVerificationConclusive=conclusive}
    end)
    if not ok then result={name=case.name,index=index,passed=false,error=tostring(result)} end
    table.insert(outcomes,result)
    emit("case_result",result)
end
-- Recreate the original problem outfit once more to test a second generation.
local ok,problem=pcall(function()
    local first=spec.cases[1]
    spawn(description(first.description))
    local result=sample(first.name.." / respawn","run",3)
    emit("respawn_result",result)
end)
if not ok then emit("respawn_result",{error=tostring(problem)}) end
local passed,failed,inconclusive=0,0,0
for _,result in outcomes do
    if result.passed then passed+=1 elseif result.structuralPass then inconclusive+=1 else failed+=1 end
end
emit("summary",{complete=true,cases=#outcomes,passed=passed,failed=failed,inconclusive=inconclusive,
    cloudPlace=game.PlaceId>0,slimRenderingVerified=false,visualReviewRequired=true})
remote:FireClient(player,"finished",string.format("Outfit tests complete: %d/%d conclusive passes. Check Output for results.",passed,#outcomes))
ended=true
if spec.autoEnd then
    task.wait(1)
    game:GetService("StudioTestService"):EndTest({complete=true,cases=#outcomes,passed=passed,
        failed=failed,inconclusive=inconclusive,proxyTransportVerified=false,slimRenderingVerified=false})
end
