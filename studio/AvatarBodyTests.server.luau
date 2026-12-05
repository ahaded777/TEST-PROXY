-- Supported Studio-only NPC test. Never changes a player's saved avatar.
local RunService = game:GetService("RunService")
if not RunService:IsStudio() then
	warn("AvatarBodyTests refuses to run outside Studio")
	return
end
local Players = game:GetService("Players")
local HttpService = game:GetService("HttpService")
local ContentProvider = game:GetService("ContentProvider")
local Storage = game:GetService("ReplicatedStorage")
local fixture = HttpService:JSONDecode(Storage:WaitForChild("AvatarBodyFixture").Value)
local report = {scope = "StudioNPC", runId = HttpService:GenerateGUID(false), proxyTransportVerified = false, accountWrites = false, results = {},
	limitations = {"NPC recreation is not an arbitrary live-game respawn test", "Supported clone simulation does not validate proxy wire encoding", "Visual quality requires frame inspection", "Sample tracks do not validate automatic animation-controller transitions"}}
local scene = Instance.new("Folder")
scene.Name = "AvatarBodyTestScene"
scene.Parent = workspace
pcall(function()
	if workspace.CurrentCamera then workspace.CurrentCamera.CFrame = CFrame.lookAt(Vector3.new(45, 32, 70), Vector3.new(40, 3, 15)) end
end)
local resultValue = Instance.new("StringValue")
resultValue.Name = "AvatarBodyTestResults"
resultValue.Parent = Storage

local function check(result, condition, message)
	if not condition then table.insert(result.failures, message) end
end

local function makeDescription(spec)
	local description = Instance.new("HumanoidDescription")
	for key, value in spec.properties do description[key] = value end
	for key, rgb in spec.colors do description[key] = Color3.fromRGB(rgb[1], rgb[2], rgb[3]) end
	local accessories = {}
	for _, entry in spec.accessories do
		local item = table.clone(entry)
		item.AccessoryType = Enum.AccessoryType[item.AccessoryType]
		table.insert(accessories, item)
	end
	description:SetAccessories(accessories, true)
	return description
end

local function makeRig(description, rigType, position, title)
	-- Default verification is retained. No bypass/Always override is supplied.
	local rig = Players:CreateHumanoidModelFromDescriptionAsync(description, Enum.HumanoidRigType[rigType])
	rig.Name = title
	rig:PivotTo(CFrame.new(position))
	rig.Parent = scene
	local humanoid = rig:FindFirstChildOfClass("Humanoid")
	local root = rig:FindFirstChild("HumanoidRootPart")
	if root and not root.Anchored then root:SetNetworkOwner(nil) end
	if humanoid then humanoid.DisplayName = title end
	local failedAssets = {}
	ContentProvider:PreloadAsync(rig:GetDescendants(), function(asset, status)
		if status ~= Enum.AssetFetchStatus.Success then table.insert(failedAssets, {asset = asset, status = status.Name}) end
	end)
	return rig, failedAssets
end

local r15Names = {"Head", "UpperTorso", "LowerTorso", "RightUpperArm", "RightLowerArm", "RightHand",
	"LeftUpperArm", "LeftLowerArm", "LeftHand", "RightUpperLeg", "RightLowerLeg", "RightFoot", "LeftUpperLeg", "LeftLowerLeg", "LeftFoot"}
local r6Names = {"Head", "Torso", "Right Arm", "Left Arm", "Right Leg", "Left Leg"}

local function audit(rig, spec, rigType, result, manifest, r6Manifest)
	local humanoid = rig:FindFirstChildOfClass("Humanoid")
	check(result, humanoid ~= nil, "Missing Humanoid")
	if not humanoid then return end
	check(result, humanoid.RigType == Enum.HumanoidRigType[rigType], "Wrong rig type")
	local applied = humanoid:GetAppliedDescription()
	for key, expected in spec.properties do
		check(result, math.abs(applied[key] - expected) < 0.0001, "Applied description differs: " .. key)
	end
	for key, rgb in spec.colors do
		local expected = Color3.fromRGB(rgb[1], rgb[2], rgb[3])
		local color = applied[key]
		check(result, math.abs(color.R - expected.R) + math.abs(color.G - expected.G) + math.abs(color.B - expected.B) < 0.01, "Wrong color: " .. key)
	end
	local actualAccessories = {}
	for _, accessory in applied:GetAccessories(true) do actualAccessories[accessory.AssetId] = accessory end
	for _, accessory in spec.accessories do
		check(result, actualAccessories[accessory.AssetId] ~= nil, "Missing accessory " .. accessory.AssetId)
		local actual = actualAccessories[accessory.AssetId]
		if actual and accessory.Order then
			check(result, actual.Order == accessory.Order, "Wrong layered accessory order")
		end
	end
	for _, partName in (rigType == "R15" and r15Names or r6Names) do
		local found = {}
		for _, child in rig:GetChildren() do if child.Name == partName and child:IsA("BasePart") then table.insert(found, child) end end
		check(result, #found == 1, "Missing/duplicate body segment: " .. partName)
		if #found == 1 then
			local size = found[1].Size
			check(result, size.X > 0 and size.Y > 0 and size.Z > 0 and size.Magnitude < 100, "Invalid size: " .. partName)
		end
	end
	for _, object in rig:GetDescendants() do
		if object:IsA("Motor6D") then
			check(result, object.Part0 ~= nil and object.Part1 ~= nil, "Unbound Motor6D: " .. object.Name)
		elseif object:IsA("AnimationConstraint") then
			check(result, object.Attachment0 ~= nil and object.Attachment1 ~= nil, "Unbound animation constraint: " .. object.Name)
		end
	end
	if spec.properties.RightLeg == 139607718 and rigType == "R15" then
		check(result, rig.RightLowerLeg.Transparency >= 0.99, "Korblox lower leg should be invisible")
		check(result, rig.RightFoot.Transparency >= 0.99, "Korblox foot should be invisible")
		check(result, rig.RightUpperLeg.Transparency < 0.99, "Korblox upper leg unexpectedly invisible")
	elseif spec.properties.RightLeg == 139607718 and rigType == "R6" then
		local meshes = {}
		for _, object in rig:GetChildren() do
			if object:IsA("CharacterMesh") and object.BodyPart == Enum.BodyPart.RightLeg then table.insert(meshes, object) end
		end
		check(result, #meshes == 1, "Missing/duplicate R6 Korblox CharacterMesh")
		if #meshes == 1 then
			check(result, meshes[1].MeshId == 101851696, "Unexpected R6 Korblox mesh")
			check(result, meshes[1].OverlayTextureId == 101851254, "Unexpected R6 Korblox overlay texture")
		end
	end
	if manifest and rigType == "R15" then
		for _, expected in manifest.parts do
			local part = rig:FindFirstChild(expected.name)
			check(result, part and part:IsA("MeshPart"), "Missing expected mesh segment " .. expected.name)
			if part and part:IsA("MeshPart") then
				local function assetNumber(value) return tonumber(string.match(value, "rbxassetid://(%d+)") or string.match(value, "[?&]id=(%d+)")) end
				check(result, assetNumber(part.MeshId) == assetNumber(expected.properties.MeshContent), "Unexpected body mesh " .. expected.name)
				check(result, math.abs(part.Transparency - expected.properties.Transparency) < 0.01, "Unexpected body visibility " .. expected.name)
				for attachmentName, _ in expected.attachments do
					check(result, part:FindFirstChild(attachmentName) ~= nil, "Missing body attachment " .. attachmentName)
				end
			end
		end
	end
	if r6Manifest and rigType == "R6" then
		local expected = r6Manifest.character_mesh
		local matches = {}
		for _, child in rig:GetChildren() do
			if child:IsA("CharacterMesh") and child.BodyPart.Value == expected.BodyPart then table.insert(matches, child) end
		end
		check(result, #matches == 1, "Missing/duplicate expected R6 body mesh")
		if #matches == 1 then
			local function identifier(uri) return tonumber(string.match(uri, "rbxassetid://(%d+)")) or 0 end
			check(result, matches[1].MeshId == identifier(expected.MeshContent), "Wrong R6 body mesh")
			check(result, matches[1].BaseTextureId == identifier(expected.BaseTextureContent), "Wrong R6 base texture")
			check(result, matches[1].OverlayTextureId == identifier(expected.OverlayTextureContent), "Wrong R6 overlay texture")
		end
	end
end

local function exercise(rig, spec, result)
	local humanoid = rig:FindFirstChildOfClass("Humanoid")
	local root = rig:FindFirstChild("HumanoidRootPart")
	assert(humanoid and root, "Missing movement rig")
	task.wait(0.8)
	local start = root.Position
	humanoid:MoveTo(start + Vector3.new(0, 0, 8))
	local deadline = os.clock() + 4
	while os.clock() < deadline and (root.Position - start).Magnitude < 4 do task.wait(0.1) end
	result.walkDistance = (root.Position - start).Magnitude
	check(result, result.walkDistance >= 4, "NPC did not walk")
	local originalSpeed = humanoid.WalkSpeed
	humanoid.WalkSpeed = math.max(24, originalSpeed * 1.5)
	local runStart = root.Position
	humanoid:MoveTo(runStart + Vector3.new(8, 0, 0))
	deadline = os.clock() + 4
	while os.clock() < deadline and (root.Position - runStart).Magnitude < 4 do task.wait(0.1) end
	result.runDistance = (root.Position - runStart).Magnitude
	check(result, result.runDistance >= 4, "NPC did not run")
	humanoid.WalkSpeed = originalSpeed
	local jumpStart = root.Position.Y
	local peak = jumpStart
	humanoid:ChangeState(Enum.HumanoidStateType.Jumping)
	deadline = os.clock() + 1.5
	while os.clock() < deadline do peak = math.max(peak, root.Position.Y); task.wait() end
	result.jumpRise = peak - jumpStart
	check(result, result.jumpRise > 0.4, "NPC did not jump")
	check(result, humanoid.Health > 0, "Humanoid died during movement")
	result.animations = {}
	local animator = humanoid:FindFirstChildOfClass("Animator")
	for _, key in {"WalkAnimation", "RunAnimation", "JumpAnimation", "IdleAnimation"} do
		local identifier = spec.properties[key]
		local source = "selected"
		if not identifier or identifier == 0 then
			local samples = fixture.recorded_animation_samples and fixture.recorded_animation_samples[humanoid.RigType.Name]
			identifier = samples and samples[key]
			source = "recorded_sample"
		end
		if not identifier or identifier == 0 then
			result.animations[key] = {status = "not_tested", reason = "No selected animation ID"}
		else
			local animation = Instance.new("Animation")
			animation.AnimationId = "rbxassetid://" .. identifier
			local ok, detail = pcall(function()
				assert(animator, "Missing Animator")
				local track = animator:LoadAnimation(animation)
				track:Play()
				task.wait(0.5)
				local playing = track.IsPlaying and track.Length > 0
				track:Stop();track:Destroy()
				return playing
			end)
			animation:Destroy()
			result.animations[key] = {status = ok and detail and "playing" or "failed", assetId = identifier, source = source, detail = tostring(detail)}
			check(result, ok and detail, "Animation did not play: " .. key)
		end
	end
end

local function cframe(spec, scale)
	local p, r = spec.position, spec.rotation
	return CFrame.new(p[1]*scale[1], p[2]*scale[2], p[3]*scale[3], table.unpack(r))
end

local function simulatePreview(target, source, manifest, fullSpec, result)
	local props = fullSpec.properties
	assert((props.BodyTypeScale or 0) == 0, "Non-classic body proportion scaling is not verified")
	local scale = {props.WidthScale or 1, props.HeightScale or 1, props.DepthScale or 1}
	local folder = Instance.new("Model");folder.Name = "XmodzLocalBodyPreview";folder.Parent = target
	local restore, welds = {}, {}
	result.geometryDeltas = {}
	local originalJoints = {}
	for _, item in target:GetDescendants() do
		if item:IsA("Motor6D") then originalJoints[item] = {item.Part0, item.Part1}
		elseif item:IsA("AnimationConstraint") then originalJoints[item] = {item.Attachment0, item.Attachment1} end
	end
	local assemblyMass = target.HumanoidRootPart.AssemblyMass
	for _, part in manifest.parts do
		local original = assert(target:FindFirstChild(part.name), "Missing target body segment")
		local sourcePart = assert(source:FindFirstChild(part.name), "Missing engine-loaded source segment")
		local anchor = assert(original:FindFirstChild(part.primary_anchor), "Missing primary rig attachment")
		-- Clone is the supported way to preserve loaded mesh data; this harness
		-- never assigns restricted MeshContent or writes any network packets.
		local visual = sourcePart:Clone()
		for _, child in visual:GetChildren() do child:Destroy() end
		visual.Anchored = false;visual.CanCollide = false;visual.CanTouch = false;visual.CanQuery = false
		visual.Massless = true;visual.RootPriority = -127
		visual.Transparency = part.properties.Transparency
		visual.Size = Vector3.new(part.properties.size[1]*scale[1], part.properties.size[2]*scale[2], part.properties.size[3]*scale[3])
		local c0 = cframe(part.attachments[part.primary_anchor], scale)
		local sourceAnchor = assert(sourcePart:FindFirstChild(part.primary_anchor), "Missing native source attachment")
		local delta = sourceAnchor.CFrame:ToObjectSpace(c0)
		local _, angle = delta:ToAxisAngle()
		local sizeError = (visual.Size - sourcePart.Size).Magnitude
		table.insert(result.geometryDeltas, {part = part.name, nativeAnchorError = delta.Position.Magnitude,
			rotationError = math.abs(angle), sizeError = sizeError, meshMatches = visual.MeshId == sourcePart.MeshId,
			textureMatches = visual.TextureID == sourcePart.TextureID})
		check(result, delta.Position.Magnitude < 0.002 and math.abs(angle) < 0.002, "Catalog/native body attachment mismatch: " .. part.name)
		check(result, sizeError < 0.002, "Catalog/native scaled body dimensions differ: " .. part.name)
		check(result, visual.MeshId == sourcePart.MeshId and visual.TextureID == sourcePart.TextureID, "Body mesh/texture clone differs: " .. part.name)
		visual.CFrame = original.CFrame * anchor.CFrame * c0:Inverse()
		visual.Parent = folder
		local weld = Instance.new("Weld")
		weld.Name = "BodyPreviewWeld";weld.Part0 = visual;weld.Part1 = original;weld.C0 = c0;weld.C1 = anchor.CFrame;weld.Parent = visual
		table.insert(welds, weld)
		table.insert(restore, {part = original, transparency = original.Transparency, visual = visual})
		original.Transparency = 1
	end
	task.wait(0.3)
	result.anchorErrors = {}
	for _, weld in welds do
		local error = ((weld.Part0.CFrame*weld.C0).Position - (weld.Part1.CFrame*weld.C1).Position).Magnitude
		table.insert(result.anchorErrors, error)
		check(result, error < 0.02, "Misaligned preview anchor")
	end
	result.assemblyMassChange = math.abs(target.HumanoidRootPart.AssemblyMass - assemblyMass)
	check(result, result.assemblyMassChange < 0.01, "Preview altered assembly mass")
	return function()
		for _, item in restore do item.part.Transparency = item.transparency;item.visual.Transparency = 1 end
		folder:Destroy()
		for joint, endpoints in originalJoints do
			if joint:IsA("Motor6D") then check(result, joint.Part0 == endpoints[1] and joint.Part1 == endpoints[2], "Preview altered a movement joint")
			else check(result, joint.Attachment0 == endpoints[1] and joint.Attachment1 == endpoints[2], "Preview altered an animation joint") end
		end
		result.rollbackApplied = true
	end
end

local function publish(result)
	resultValue.Value = HttpService:JSONEncode(report)
	if result then
		result.runId = report.runId
		local encoded = HttpService:JSONEncode(result)
		if #encoded <= 600 then
			print("AVATAR_BODY_TEST_RESULT " .. encoded)
		else
			-- Studio truncates long log lines. Preserve complete evidence using
			-- bounded chunks, including strings containing escaped JSON or UTF-8.
			local chunks, first = {}, 1
			while first <= #encoded do
				local last = math.min(first + 239, #encoded)
				if last < #encoded then last = utf8.offset(encoded, 0, last + 1) - 1 end
				table.insert(chunks, string.sub(encoded, first, last));first = last + 1
			end
			for index, data in chunks do
				print("AVATAR_BODY_TEST_RESULT_CHUNK " .. HttpService:JSONEncode({runId = report.runId,
					resultIndex = #report.results, index = index, total = #chunks, data = data}))
			end
		end
	end
	local failures, incomplete = 0, 0
	for _, entry in report.results do
		if #entry.failures > 0 then failures += 1 end
		if not entry.passed then incomplete += 1 end
	end
	print("AVATAR_BODY_TEST_SUMMARY " .. HttpService:JSONEncode({runId = report.runId, complete = report.complete == true,
		results = #report.results, failedCases = failures, incompleteCases = incomplete, proxyTransportVerified = false}))
end

local function convertRigToAnimationConstraints(rig)
	local converted = 0
	for _, item in rig:GetDescendants() do
		if item:IsA("Motor6D") and item.Part0 and item.Part1 then
			local attName = item.Name .. "RigAttachment"
			local att0 = item.Part0:FindFirstChild(attName) or item.Part0:FindFirstChildOfClass("Attachment")
			local att1 = item.Part1:FindFirstChild(attName) or item.Part1:FindFirstChildOfClass("Attachment")
			if att0 and att1 then
				local anim = Instance.new("AnimationConstraint")
				anim.Name = item.Name
				anim.Attachment0 = att0
				anim.Attachment1 = att1
				anim.Parent = item.Parent
				local socket = Instance.new("BallSocketConstraint")
				socket.Name = item.Name .. "BallSocket"
				socket.Attachment0 = att0
				socket.Attachment1 = att1
				socket.Parent = item.Parent
				item:Destroy()
				converted += 1
			end
		end
	end
	return converted
end

for index, case in fixture.cases do
	for rigIndex, rigType in case.rigs do
		for generation = 1, fixture.npc_recreations do
			local result = {case = case.name, origin = case.origin or fixture.origin, rig = rigType, generation = generation, mode = "engine_description", failures = {}, unsupported = case.description.unsupported}
			local ok, reason = pcall(function()
				local desc = makeDescription(case.description)
				local rig, failed = makeRig(desc, rigType, Vector3.new((index-1)*30, 7, (rigIndex-1)*24), case.name.." "..rigType)
				result.failedAssets = failed
				check(result, #failed == 0, "Asset loading failed")
				audit(rig, case.description, rigType, result, case.body_manifest, case.r6_manifest)
				exercise(rig, case.description, result)
				if generation < fixture.npc_recreations then rig:Destroy() end
				desc:Destroy()
			end)
			if not ok then table.insert(result.failures, tostring(reason)) end
			result.passed = #result.failures == 0 and #case.description.unsupported == 0
			table.insert(report.results, result);publish(result)
		end
	end
end

local fullSpec = fixture.cases[1].description
	for index, manifest in fixture.body_previews do
	for generation = 1, fixture.npc_recreations do
		local result = {case = "RigidPreview"..manifest.asset_id, rig = "R15", generation = generation, mode = "supported_clone_simulation", failures = {}}
		local ok, reason = pcall(function()
			local description = makeDescription(fullSpec)
			local source, failed = makeRig(description, "R15", Vector3.new(120, 7, index*24), "Preview source")
			source.Parent = Storage
			description[manifest.slot] = 0
			local target, targetFailed = makeRig(description, "R15", Vector3.new(120, 7, index*24), "Preview target")
			check(result, #failed == 0 and #targetFailed == 0, "Preview source/target asset load failed")
			local rollback = simulatePreview(target, source, manifest, fullSpec, result)
			exercise(target, fullSpec, result)
			rollback();source:Destroy();description:Destroy()
			if generation < fixture.npc_recreations then target:Destroy() end
		end)
		if not ok then table.insert(result.failures, tostring(reason)) end
		result.passed = #result.failures == 0
		table.insert(report.results, result);publish(result)
	end
end
if fixture.rig_adapter_cases then
	for index, adapterCase in fixture.rig_adapter_cases do
		local result = {case = adapterCase.name, target = adapterCase.target, rig = adapterCase.rig, jointMode = adapterCase.joint_mode, mode = "rig_adapter_simulation", failures = {}, unsupported = adapterCase.description.unsupported}
		local ok, reason = pcall(function()
			local desc = makeDescription(adapterCase.description)
			local rig, failed = makeRig(desc, adapterCase.rig, Vector3.new(180 + (index-1)*24, 7, 0), adapterCase.name)
			result.failedAssets = failed
			check(result, #failed == 0, "Asset loading failed")
			if adapterCase.joint_mode == "AnimationConstraint" then
				local converted = convertRigToAnimationConstraints(rig)
				result.convertedAnimationConstraints = converted
				check(result, converted > 0, "No Motor6D joints converted to AnimationConstraint")
			elseif adapterCase.joint_mode == "SLIM" then
				pcall(function() rig.LevelOfDetail = Enum.ModelLevelOfDetail.SLIM end)
				result.requiresInitialSpawnOnly = true
			end
			audit(rig, adapterCase.description, adapterCase.rig, result, nil, nil)
			exercise(rig, adapterCase.description, result)
			desc:Destroy()
		end)
		if not ok then table.insert(result.failures, tostring(reason)) end
		result.passed = #result.failures == 0 and #adapterCase.description.unsupported == 0
		table.insert(report.results, result);publish(result)
	end
end
report.complete = true
report.allExecutedChecksPassed = true
for _, result in report.results do if not result.passed then report.allExecutedChecksPassed = false end end
publish()

-- Retain a clearly labeled local NPC demonstration for visual inspection.
-- Stopping this Studio simulation removes it; no Player character is changed.
if #fixture.body_previews > 0 then
	local ok, reason = pcall(function()
		local manifest = fixture.body_previews[1]
		local description = makeDescription(fullSpec)
		local source = makeRig(description, "R15", Vector3.new(0, 7, -24), "Visual source")
		source.Parent = Storage
		local reference = makeRig(description, "R15", Vector3.new(8, 7, -24), "Native Korblox reference")
		description[manifest.slot] = 0
		local target = makeRig(description, "R15", Vector3.new(0, 7, -24), "Korblox Preview - Studio Only")
		local comparison = Instance.new("Model");comparison.Name = "Korblox Comparison - Studio Only";comparison.Parent = scene
		target.Parent = comparison;reference.Parent = comparison
		local diagnostic = {failures = {}}
		simulatePreview(target, source, manifest, fullSpec, diagnostic)
		if workspace.CurrentCamera then
			workspace.CurrentCamera.CFrame = CFrame.lookAt(target.HumanoidRootPart.Position + Vector3.new(5, 3, 8), target.HumanoidRootPart.Position)
		end
		print("AVATAR_BODY_PREVIEW_READY " .. HttpService:JSONEncode({failures = diagnostic.failures, geometryDeltas = diagnostic.geometryDeltas, proxyTransportVerified = false}))
	end)
	if not ok then warn("AVATAR_BODY_PREVIEW_ERROR " .. tostring(reason)) end
end
