-- Universal client-local cosmetic overlay for controlled experiences & Studio.
-- Supports R15, R6, AnimationConstraint rigs, BotSkins/NPC external models,
-- missing limbs, respawns, and camera changes while leaving gameplay physics,
-- collisions, and other players' views completely intact.
local Players = game:GetService("Players")
local RunService = game:GetService("RunService")
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local HttpService = game:GetService("HttpService")

local localPlayer = Players.LocalPlayer
local specNode = ReplicatedStorage:WaitForChild("XmodzUniversalCosmeticSpec")
local spec = HttpService:JSONDecode(specNode.Value)

local activeCleanup = nil
local renderConnection = nil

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

local function resolveSourceCharacter(spawned)
	if spawned:FindFirstChild("HumanoidRootPart") or spawned:FindFirstChild("Torso") or spawned:FindFirstChild("UpperTorso") then
		return spawned
	end
	-- Handle BotSkins / external NPC visual rigs named user_<UserId>
	local botFolder = ReplicatedStorage:FindFirstChild("BotSkins") or workspace:FindFirstChild("BotSkins")
	if botFolder then
		local ext = botFolder:FindFirstChild("user_" .. tostring(localPlayer.UserId))
		if ext and ext:IsA("Model") then
			return ext
		end
	end
	return spawned
end

local function hideLocally(model)
	local saved = {}
	for _, obj in ipairs(model:GetDescendants()) do
		if obj:IsA("BasePart") or obj:IsA("Decal") then
			saved[obj] = obj.LocalTransparencyModifier
			obj.LocalTransparencyModifier = 1
		end
	end
	local conn = model.DescendantAdded:Connect(function(obj)
		if obj:IsA("BasePart") or obj:IsA("Decal") then
			saved[obj] = obj.LocalTransparencyModifier
			obj.LocalTransparencyModifier = 1
		end
	end)
	return function()
		conn:Disconnect()
		for obj, prev in pairs(saved) do
			if obj and obj.Parent then
				obj.LocalTransparencyModifier = prev
			end
		end
	end
end

local function clearOverlay()
	if renderConnection then
		renderConnection:Disconnect()
		renderConnection = nil
	end
	if activeCleanup then
		activeCleanup()
		activeCleanup = nil
	end
end

local function attachOverlay(spawned)
	clearOverlay()
	local sourceModel = resolveSourceCharacter(spawned)
	local sourceRoot = sourceModel:WaitForChild("HumanoidRootPart", 5) or sourceModel.PrimaryPart
	local sourceHumanoid = spawned:FindFirstChildOfClass("Humanoid") or sourceModel:FindFirstChildOfClass("Humanoid")
	if not sourceRoot then
		return
	end

	local targetRig = (sourceHumanoid and sourceHumanoid.RigType == Enum.HumanoidRigType.R6)
		and Enum.HumanoidRigType.R6 or Enum.HumanoidRigType.R15
	local descSpec = (targetRig == Enum.HumanoidRigType.R6 and spec.r6Description) or spec.r15Description or spec.description
	local ok, visualModel = pcall(function()
		local desc = buildDescription(descSpec)
		local built = Players:CreateHumanoidModelFromDescriptionAsync(desc, targetRig)
		desc:Destroy()
		return built
	end)
	if not ok or not visualModel then
		warn("UniversalCosmeticOverlay failed to construct local visual: " .. tostring(visualModel))
		return
	end

	visualModel.Name = "XmodzLocalCosmeticOverlay"
	for _, obj in ipairs(visualModel:GetDescendants()) do
		if obj:IsA("BaseScript") then
			obj:Destroy()
		elseif obj:IsA("BasePart") then
			obj.Anchored = (obj.Name == "HumanoidRootPart")
			obj.CanCollide = false
			obj.CanTouch = false
			obj.CanQuery = false
			obj.Massless = true
		end
	end
	local vHumanoid = visualModel:FindFirstChildOfClass("Humanoid")
	if vHumanoid then
		vHumanoid.DisplayDistanceType = Enum.HumanoidDisplayDistanceType.None
		vHumanoid.EvaluateStateMachine = false
	end

	visualModel:PivotTo(sourceRoot.CFrame)
	visualModel.Parent = workspace
	local restoreVisibility = hideLocally(sourceModel)
	if sourceModel ~= spawned then
		local restoreSpawned = hideLocally(spawned)
		local oldRestore = restoreVisibility
		restoreVisibility = function()
			oldRestore()
			restoreSpawned()
		end
	end

	local vRoot = visualModel:FindFirstChild("HumanoidRootPart")
	local limbMap = {}
	for _, part in ipairs(visualModel:GetChildren()) do
		if part:IsA("BasePart") and part.Name ~= "HumanoidRootPart" then
			local matching = sourceModel:FindFirstChild(part.Name)
			if matching and matching:IsA("BasePart") then
				limbMap[part] = matching
			end
		end
	end

	renderConnection = RunService.RenderStepped:Connect(function()
		if not (sourceModel.Parent and sourceRoot.Parent and visualModel.Parent) then
			return
		end
		if vRoot then
			vRoot.CFrame = sourceRoot.CFrame
		end
		for vPart, sPart in pairs(limbMap) do
			if sPart.Parent then
				vPart.CFrame = sPart.CFrame
			end
		end
	end)

	-- Ensure camera remains bound to the gameplay Humanoid across rig/character swaps
	if sourceHumanoid and workspace.CurrentCamera then
		workspace.CurrentCamera.CameraType = Enum.CameraType.Custom
		workspace.CurrentCamera.CameraSubject = sourceHumanoid
	end

	local diedConn
	if sourceHumanoid then
		diedConn = sourceHumanoid.Died:Connect(function()
			clearOverlay()
		end)
	end

	activeCleanup = function()
		if diedConn then
			diedConn:Disconnect()
		end
		restoreVisibility()
		if visualModel and visualModel.Parent then
			visualModel:Destroy()
		end
	end
end

localPlayer.CharacterAdded:Connect(attachOverlay)
localPlayer.CharacterRemoving:Connect(function()
	clearOverlay()
end)
if localPlayer.Character then
	task.spawn(attachOverlay, localPlayer.Character)
end
