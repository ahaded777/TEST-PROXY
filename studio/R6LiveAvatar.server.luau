-- Controlled R6 experience & Studio verification controller.
-- Applies an explicit local HumanoidDescription via Roblox's supported
-- Players:CreateHumanoidModelFromDescriptionAsync(..., Enum.HumanoidRigType.R6).
-- Never writes account avatars, purchases items, or injects raw packets.
local RunService = game:GetService("RunService")
local Players = game:GetService("Players")
local HttpService = game:GetService("HttpService")
local ContentProvider = game:GetService("ContentProvider")
local ReplicatedStorage = game:GetService("ReplicatedStorage")

local specNode = ReplicatedStorage:WaitForChild("XmodzR6AvatarSpec")
local spec = HttpService:JSONDecode(specNode.Value)
if not RunService:IsStudio() and spec.allowControlledExperience ~= true then
	warn("R6LiveAvatar requires Roblox Studio or explicit controlled-experience opt-in")
	return
end

local R6_PARTS = {"Head", "Torso", "Left Arm", "Right Arm", "Left Leg", "Right Leg"}
local R6_JOINTS = {"RootJoint", "Neck", "Left Shoulder", "Right Shoulder", "Left Hip", "Right Hip"}

local function buildDescription(descSpec)
	local desc = Instance.new("HumanoidDescription")
	for key, value in pairs(descSpec.properties or {}) do
		desc[key] = value
	end
	for key, rgb in pairs(descSpec.colors or {}) do
		desc[key] = Color3.fromRGB(rgb[1], rgb[2], rgb[3])
	end
	local accessories = {}
	for _, entry in ipairs(descSpec.accessories or {}) do
		local item = table.clone(entry)
		item.AccessoryType = Enum.AccessoryType[item.AccessoryType]
		table.insert(accessories, item)
	end
	desc:SetAccessories(accessories, true)
	return desc
end

local function auditR6Model(rig, descSpec)
	local failures = {}
	local humanoid = rig:FindFirstChildOfClass("Humanoid")
	if not humanoid then
		table.insert(failures, "Missing Humanoid")
		return false, failures
	end
	if humanoid.RigType ~= Enum.HumanoidRigType.R6 then
		table.insert(failures, "Expected Enum.HumanoidRigType.R6")
	end
	for _, partName in ipairs(R6_PARTS) do
		local part = rig:FindFirstChild(partName)
		if not (part and part:IsA("BasePart")) then
			table.insert(failures, "Missing R6 body part: " .. partName)
		end
	end
	local seenJoints = {}
	for _, obj in ipairs(rig:GetDescendants()) do
		if obj:IsA("Motor6D") then
			seenJoints[obj.Name] = true
			if not (obj.Part0 and obj.Part1) then
				table.insert(failures, "Unbound R6 Motor6D: " .. obj.Name)
			end
		end
	end
	for _, jointName in ipairs(R6_JOINTS) do
		if not seenJoints[jointName] then
			table.insert(failures, "Missing R6 joint: " .. jointName)
		end
	end
	local applied = humanoid:GetAppliedDescription()
	local appliedAccessories = {}
	for _, acc in ipairs(applied:GetAccessories(true)) do
		appliedAccessories[acc.AssetId] = true
	end
	for _, acc in ipairs(descSpec.accessories or {}) do
		if not appliedAccessories[acc.AssetId] then
			table.insert(failures, "Missing R6 accessory: " .. tostring(acc.AssetId))
		end
	end
	return #failures == 0, failures
end

local function applyR6ToPlayer(player)
	local swapping = false
	player.CharacterAdded:Connect(function(spawned)
		if swapping or spawned:GetAttribute("XmodzR6Applied") then
			return
		end
		swapping = true
		local ok, err = pcall(function()
			local root = spawned:WaitForChild("HumanoidRootPart", 5)
			local spawnPivot = root and spawned:GetPivot() or CFrame.new(0, 5, 0)
			local desc = buildDescription(spec.description)
			local r6Rig = Players:CreateHumanoidModelFromDescriptionAsync(desc, Enum.HumanoidRigType.R6)
			r6Rig.Name = player.Name
			r6Rig:SetAttribute("XmodzR6Applied", true)
			r6Rig:PivotTo(spawnPivot)

			-- Preserve or clone a standard R6 Animate script if none came with the model
			if not r6Rig:FindFirstChild("Animate") then
				local existingAnimate = spawned:FindFirstChild("Animate")
				if existingAnimate then
					existingAnimate:Clone().Parent = r6Rig
				end
			end

			local failedAssets = {}
			ContentProvider:PreloadAsync(r6Rig:GetDescendants(), function(asset, status)
				if status ~= Enum.AssetFetchStatus.Success then
					table.insert(failedAssets, {asset = asset, status = status.Name})
				end
			end)

			local valid, failures = auditR6Model(r6Rig, spec.description)
			player.Character = r6Rig
			r6Rig.Parent = workspace
			if spawned and spawned.Parent then
				spawned:Destroy()
			end
			desc:Destroy()

			print("R6_LIVE_AVATAR_RESULT " .. HttpService:JSONEncode({
				scope = "ControlledR6Player",
				player = player.Name,
				validR6Rig = valid,
				failures = failures,
				failedAssets = failedAssets,
				accountWrites = false,
			}))
		end)
		if not ok then
			warn("R6LiveAvatar failed for player " .. player.Name .. ": " .. tostring(err))
		end
		task.defer(function()
			swapping = false
		end)
	end)
end

Players.PlayerAdded:Connect(applyR6ToPlayer)
for _, player in ipairs(Players:GetPlayers()) do
	applyR6ToPlayer(player)
end

-- In Studio Run (F8) with no active human players, spawn and verify a live R6 NPC.
task.delay(0.5, function()
	if #Players:GetPlayers() > 0 then
		return
	end
	local ok, err = pcall(function()
		local desc = buildDescription(spec.description)
		local npc = Players:CreateHumanoidModelFromDescriptionAsync(desc, Enum.HumanoidRigType.R6)
		npc.Name = "XmodzR6VerificationNPC"
		npc:PivotTo(CFrame.new(0, 5, 0))
		npc.Parent = workspace
		local humanoid = npc:FindFirstChildOfClass("Humanoid")
		local root = npc:FindFirstChild("HumanoidRootPart")
		local failedAssets = {}
		ContentProvider:PreloadAsync(npc:GetDescendants(), function(asset, status)
			if status ~= Enum.AssetFetchStatus.Success then
				table.insert(failedAssets, {asset = asset, status = status.Name})
			end
		end)
		local valid, failures = auditR6Model(npc, spec.description)
		if humanoid and root then
			local startPos = root.Position
			humanoid:MoveTo(startPos + Vector3.new(0, 0, 8))
			task.wait(1.0)
			if (root.Position - startPos).Magnitude < 1 then
				table.insert(failures, "R6 verification NPC did not walk")
				valid = false
			end
		end
		desc:Destroy()
		print("R6_LIVE_AVATAR_RESULT " .. HttpService:JSONEncode({
			scope = "StudioR6VerificationNPC",
			validR6Rig = valid,
			failures = failures,
			failedAssets = failedAssets,
			accountWrites = false,
		}))
	end)
	if not ok then
		warn("R6LiveAvatar Studio NPC verification failed: " .. tostring(err))
	end
end)
