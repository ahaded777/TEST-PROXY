-- A quiet test server. Keep Roblox's normal character/appearance pipeline.
-- SLIM is configured on Workspace in the place, never emulated with clones.
local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local HttpService = game:GetService("HttpService")
local RunService = game:GetService("RunService")

local command = ReplicatedStorage:WaitForChild("AvatarLabCommand")
local stations = {
    Home = Vector3.new(0, 5, 0), Near = Vector3.new(64, 5, 0),
    Mid = Vector3.new(256, 5, 0), Far = Vector3.new(768, 5, 0),
    Distant = Vector3.new(1536, 5, 0),
}
local lastCommand = {}
local lastRespawn = {}

local function report(kind, data)
    data.kind = kind
    print("AVATAR_LAB_EVENT " .. HttpService:JSONEncode(data))
end

local function watchCharacter(player, character)
    local humanoid = character:WaitForChild("Humanoid", 15)
    if not humanoid or player.Character ~= character then return end
    -- Health is independent of the avatar's meshes, accessories and rig.
    humanoid.MaxHealth = 1000000
    humanoid.Health = humanoid.MaxHealth
    humanoid.HealthChanged:Connect(function(health)
        if health > 0 and health < humanoid.MaxHealth then
            humanoid.Health = humanoid.MaxHealth
        end
    end)
    report("spawn", {rig = humanoid.RigType.Name, studio = RunService:IsStudio(),
        cloudPlace = game.PlaceId > 0, noCombat = true})
end

local function watchPlayer(player)
    player.CharacterAdded:Connect(function(character) watchCharacter(player, character) end)
    if player.Character then task.spawn(watchCharacter, player, player.Character) end
end
Players.PlayerAdded:Connect(watchPlayer)
Players.PlayerRemoving:Connect(function(player)
    lastCommand[player] = nil
    lastRespawn[player] = nil
end)
for _, player in Players:GetPlayers() do watchPlayer(player) end

command.OnServerEvent:Connect(function(player, action)
    -- Only predefined actions on the requesting player's own character.
    if type(action) ~= "string" then return end
    local now = os.clock()
    if now - (lastCommand[player] or -math.huge) < 0.3 then return end
    lastCommand[player] = now
    if action == "Respawn" then
        if now - (lastRespawn[player] or -math.huge) < 5 then return end
        lastRespawn[player] = now
        task.spawn(function()
            local ok, problem = pcall(function() player:LoadCharacterAsync() end)
            if not ok then warn("Avatar Lab respawn failed: " .. tostring(problem)) end
        end)
        return
    end
    local target = stations[action]
    local character = player.Character
    if target and character and character:FindFirstChild("HumanoidRootPart") then
        local humanoid = character:FindFirstChildOfClass("Humanoid")
        if humanoid then humanoid.Sit = false end
        character:PivotTo(CFrame.new(target))
    end
end)

report("ready", {cloudPlace = game.PlaceId > 0, noCombat = true,
    avatarPipeline = "Roblox default", automaticOutfitOverride = false})
