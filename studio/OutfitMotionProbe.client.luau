-- Temporary Studio player probe. Never runs in published Roblox Player servers.
local RunService = game:GetService("RunService")
if not RunService:IsStudio() then return end
local Players = game:GetService("Players")
local Storage = game:GetService("ReplicatedStorage")
local player = Players.LocalPlayer
local gui = script.Parent
local remote = Storage:WaitForChild(gui:GetAttribute("ControlName"), 20)
if not remote then return end
local controls
pcall(function()
    controls=require(player:WaitForChild("PlayerScripts"):WaitForChild("PlayerModule")):GetControls()
    controls:Disable()
end)
local text = Instance.new("TextLabel")
text.Size = UDim2.new(1, -32, 0, 42)
text.Position = UDim2.fromOffset(16, 6)
text.BackgroundColor3 = Color3.fromRGB(22, 33, 48)
text.TextColor3 = Color3.new(1,1,1)
text.Font = Enum.Font.GothamMedium
text.TextSize = 14
text.TextWrapped = true
text.Parent = gui

local function audit(character, result)
    local count = 0
    for _, accessory in character:GetChildren() do
        if not accessory:IsA("Accessory") then continue end
        count += 1
        local handle = accessory:FindFirstChild("Handle")
        local weld = handle and handle:FindFirstChild("AccessoryWeld")
        local attachment = handle and handle:FindFirstChildWhichIsA("Attachment")
        local socket
        if handle and attachment then
            for _,part in character:GetChildren() do
                if part:IsA("BasePart") then
                    local found=part:FindFirstChild(attachment.Name)
                    if found and found:IsA("Attachment") then
                        if socket then socket=nil;break end
                        socket=found
                    end
                end
            end
        end
        if not handle or not attachment or not socket then
            result.unverified[accessory.Name] = true
            continue
        end
        local expected = socket.WorldCFrame * attachment.CFrame:Inverse()
        result.maxSocketError = math.max(result.maxSocketError,(handle.Position-expected.Position).Magnitude)
        result.mountParts[accessory.Name] = socket.Parent.Name
        if weld and weld:IsA("JointInstance") and weld.Part0 and weld.Part1 then
            if not weld.Part1:IsDescendantOf(character) then result.wrongParent[accessory.Name] = true end
            local error = ((weld.Part0.CFrame*weld.C0).Position-(weld.Part1.CFrame*weld.C1).Position).Magnitude
            result.maxJointError = math.max(result.maxJointError, error)
            result.visibleJointSamples += 1
        end
        result.verifiedSamples += 1
    end
    result.accessories = count
    result.minAccessories=math.min(result.minAccessories,count)
    result.maxAccessories=math.max(result.maxAccessories,count)
end
local function keys(set)
    local out = {}
    for key in set do table.insert(out,key) end
    table.sort(out)
    return out
end
remote.OnClientEvent:Connect(function(action, request)
    if action == "finished" then
        if controls then controls:Enable() end
        text.Text=request
        return
    end
    if action == "status" then text.Text = request; return end
    if action ~= "sample" then return end
    local untilTime=os.clock()+5
    while player.Character~=request.character and os.clock()<untilTime do task.wait(.1) end
    local character = player.Character
    local humanoid = character and character:FindFirstChildOfClass("Humanoid")
    local root = character and character:FindFirstChild("HumanoidRootPart")
    if not humanoid or not root or character~=request.character then
        remote:FireServer("sample",{tag=request.tag,error="No character"})
        return
    end
    text.Text = request.title .. " | " .. request.phase .. " | native Roblox outfit test"
    local result = {tag=request.tag,phase=request.phase,frames=0,verifiedSamples=0,
        maxJointError=0,maxSocketError=0,unverified={},wrongParent={},mountParts={},accessories=0,
        minAccessories=math.huge,maxAccessories=0,
        movementDistance=0,verticalGain=0,visibleJointSamples=0}
    local origin = root.Position
    local start = os.clock()
    local moving = request.phase == "run" or request.phase == "jump"
    humanoid.Sit = request.phase == "sit"
    local jumped = false
    local nextMove = 0
    while os.clock()-start < request.duration and player.Character == character do
        RunService.RenderStepped:Wait()
        local elapsed = os.clock()-start
        if moving and elapsed >= nextMove then
            humanoid.WalkSpeed = 20
            humanoid:MoveTo(origin+Vector3.new(elapsed < request.duration/2 and 12 or -12,0,0))
            nextMove = elapsed+.6
        end
        if request.phase == "jump" and not jumped and elapsed > .4 then humanoid.Jump=true;jumped=true end
        result.frames += 1
        result.movementDistance=math.max(result.movementDistance,(root.Position-origin).Magnitude)
        result.verticalGain=math.max(result.verticalGain,root.Position.Y-origin.Y)
        if elapsed > .25 then audit(character,result) end
    end
    humanoid:Move(Vector3.zero)
    humanoid.Sit = false
    result.unverified = keys(result.unverified)
    result.wrongParent = keys(result.wrongParent)
    result.characterStable = player.Character == character
    remote:FireServer("sample",result)
end)
remote:FireServer("ready")
