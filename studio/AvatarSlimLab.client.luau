local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local RunService = game:GetService("RunService")
local UserInputService = game:GetService("UserInputService")
local player = Players.LocalPlayer
local command = ReplicatedStorage:WaitForChild("AvatarLabCommand")

local gui = Instance.new("ScreenGui")
gui.Name = "AvatarSlimLab"
gui.ResetOnSpawn = false
gui.Parent = player:WaitForChild("PlayerGui")
local panel = Instance.new("Frame")
panel.Size = UDim2.fromOffset(288, 390)
panel.Position = UDim2.fromOffset(16, 76)
panel.BackgroundColor3 = Color3.fromRGB(17, 25, 39)
panel.BackgroundTransparency = 0.08
panel.Parent = gui
Instance.new("UICorner", panel).CornerRadius = UDim.new(0, 12)

local function label(text, y, height, size)
    local item = Instance.new("TextLabel")
    item.Size = UDim2.new(1, -24, 0, height)
    item.Position = UDim2.fromOffset(12, y)
    item.BackgroundTransparency = 1
    item.TextColor3 = Color3.fromRGB(228, 237, 247)
    item.Font = Enum.Font.Gotham
    item.TextSize = size or 13
    item.TextXAlignment = Enum.TextXAlignment.Left
    item.TextWrapped = true
    item.Text = text
    item.Parent = panel
    return item
end
label("AVATAR / SLIM LAB", 12, 25, 19)
label("No combat. Test your normal avatar + proxy.\nH: hide panel   |   WASD: move", 42, 39)
local state = label("Waiting for character...", 86, 48)
local audit = label("", 136, 36)
local notice = label("", 340, 44, 12)

local function button(text, x, y, width, callback)
    local item = Instance.new("TextButton")
    item.Size = UDim2.fromOffset(width, 32)
    item.Position = UDim2.fromOffset(x, y)
    item.BackgroundColor3 = Color3.fromRGB(43, 64, 85)
    item.TextColor3 = Color3.new(1, 1, 1)
    item.Font = Enum.Font.GothamMedium
    item.TextSize = 12
    item.Text = text
    item.Parent = panel
    Instance.new("UICorner", item).CornerRadius = UDim.new(0, 6)
    item.Activated:Connect(callback)
    return item
end

local running = false
local cameraMode = "Free"
local orbitAngle = 0
local speed = 16
local route = nil
local routeIndex = 1
local nextMove = 0
local function getCharacter()
    local character = player.Character
    local humanoid = character and character:FindFirstChildOfClass("Humanoid")
    local root = character and character:FindFirstChild("HumanoidRootPart")
    return character, humanoid, root
end
local function stopLoop()
    running = false
    route = nil
    local _, humanoid = getCharacter()
    if humanoid then humanoid:Move(Vector3.zero) end
end
local function setCamera(mode)
    cameraMode = mode
    local camera = workspace.CurrentCamera
    local _, humanoid = getCharacter()
    if camera and mode == "Free" then
        camera.CameraType = Enum.CameraType.Custom
        if humanoid then camera.CameraSubject = humanoid end
    end
end

local loopButton
loopButton = button("Run loop", 12, 180, 126, function()
    if running then stopLoop() else
        local _, humanoid, root = getCharacter()
        if not humanoid or not root then return end
        humanoid.Sit = false
        local center = root.Position
        route = {center + Vector3.new(18,0,18), center + Vector3.new(-18,0,18),
            center + Vector3.new(-18,0,-18), center + Vector3.new(18,0,-18)}
        routeIndex = 1
        nextMove = 0
        running = true
    end
end)
button("Walk / run", 148, 180, 128, function()
    speed = speed == 16 and 24 or 16
    local _, humanoid = getCharacter()
    if humanoid then humanoid.WalkSpeed = speed end
end)
button("Jump", 12, 220, 80, function()
    local _, humanoid = getCharacter()
    if humanoid then humanoid.Sit = false; humanoid.Jump = true end
end)
button("Sit / stand", 102, 220, 82, function()
    stopLoop()
    local _, humanoid = getCharacter()
    if humanoid then humanoid.Sit = not humanoid.Sit end
end)
button("Respawn", 194, 220, 82, function() stopLoop();command:FireServer("Respawn") end)
for index, mode in {"Free", "Front", "Side", "Orbit"} do
    button(mode, 12+(index-1)*67, 260, 63, function() setCamera(mode) end)
end
for index, station in {{"Home","Home"},{"64","Near"},{"256","Mid"},{"768","Far"},{"1536","Distant"}} do
    button(station[1], 12+(index-1)*54, 300, 48, function()
        stopLoop()
        command:FireServer(station[2])
    end)
end
UserInputService.InputBegan:Connect(function(input, processed)
    if processed then return end
    if input.KeyCode == Enum.KeyCode.H then panel.Visible = not panel.Visible end
    if table.find({Enum.KeyCode.W,Enum.KeyCode.A,Enum.KeyCode.S,Enum.KeyCode.D}, input.KeyCode) then stopLoop() end
end)
player.CharacterAdded:Connect(function()
    stopLoop()
    setCamera("Free")
end)

local lastAudit = 0
RunService.RenderStepped:Connect(function(delta)
    local character, humanoid, root = getCharacter()
    if not humanoid or not root then return end
    if running and route then
        local target = route[routeIndex]
        if (root.Position-target).Magnitude < 4 then
            routeIndex = routeIndex % #route + 1
            nextMove = 0
        end
        if os.clock() >= nextMove then
            humanoid.WalkSpeed = speed
            humanoid:MoveTo(route[routeIndex])
            nextMove = os.clock()+0.8
        end
    end
    loopButton.Text = running and "Stop loop" or "Run loop"
    local camera = workspace.CurrentCamera
    if cameraMode ~= "Free" and camera then
        orbitAngle += delta * 0.4
        local offset = cameraMode == "Front" and Vector3.new(0,3,-15)
            or cameraMode == "Side" and Vector3.new(15,3,0)
            or Vector3.new(math.sin(orbitAngle)*16,4,math.cos(orbitAngle)*16)
        camera.CameraType = Enum.CameraType.Scriptable
        local focus = root.Position+Vector3.new(0,1.6,0)
        local position = cameraMode == "Orbit" and root.Position+offset or root.CFrame:PointToWorldSpace(offset)
        camera.CFrame = CFrame.lookAt(position, focus)
    end
    if os.clock()-lastAudit < 0.75 then return end
    lastAudit = os.clock()
    local count, loose = 0, 0
    for _, item in character:GetChildren() do
        if item:IsA("Accessory") then
            count += 1
            local handle = item:FindFirstChild("Handle")
            local weld = handle and handle:FindFirstChild("AccessoryWeld")
            if not weld or not weld:IsA("JointInstance") or not weld.Part1 or not weld.Part1:IsDescendantOf(character) then loose += 1 end
        end
    end
    state.Text = string.format("Rig: %s   |   %s\nSpeed: %d   |   X: %.0f studs", humanoid.RigType.Name,
        game.PlaceId > 0 and "Cloud place" or "Local file", speed, root.Position.X)
    -- SLIM can omit instance joints from the client graph. Missing Lua-visible
    -- joints are unverified, not proof that a visibly worn accessory is loose.
    audit.Text = string.format("Accessories: %d   |   Unverified welds: %d\nCamera: %s", count, loose, cameraMode)
    notice.Text = game.PlaceId == 0 and "Publish + enable Team Create for real SLIM. Local Play alone does not prove SLIM."
        or "SLIM needs 2 player clients at distance. Creator: F9 > DebugVisualizations > SlimTintMode."
end)
