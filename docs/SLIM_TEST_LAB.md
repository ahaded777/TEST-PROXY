# Avatar / SLIM Lab

Generate the independent Studio place with:

```powershell
.venv\Scripts\python.exe build_slim_test_place.py
```

The generated file is `diagnostics/slim-avatar-lab/AvatarSlimLab.rbxlx`. Its manifest records cloud publication and SLIM verification separately; generating or playing a local file never marks cloud SLIM as verified.

The lab has no weapons, combat, hostile NPCs or outfit replacement scripts. It keeps Roblox's normal character loader so the proxy can be tested against the real server/client avatar pipeline. Health is replenished while alive. The panel offers walking/running, a movement loop, jumping, sitting, respawning, camera angles and safe stations at 0, 64, 256, 768 and 1536 studs. WASD cancels the movement loop; H hides the panel.

Workspace saves `StreamingEnabled = true`, `EnableSLIMAvatars = Enabled`, `ModelStreamingBehavior = Improved`, minimum radius 64 and target radius 128. Static landmark models use `LevelOfDetail = SLIM`.

Save this as a **new, private experience** owned by the intended account. Keep Team Create enabled. Review the Data Sharing choice yourself in Studio's save dialog. Set Avatar Settings to R15 and retain player-choice appearance without custom body overrides. Publish the game, let cloud transcoding finish, and play through Roblox Player for a live-server test.

For visual SLIM-avatar verification, use two player clients at different distance stations. Creator-only F9 → DebugVisualizations → SlimTintMode distinguishes an actual SLIM representation from ordinary rendering. Local Play, an NPC, or an enabled Workspace property alone does not prove an avatar is currently rendered as SLIM. R6 avatars are excluded from SLIM avatar rendering.

The panel's **Unverified welds** count means a normal instance joint was not visible to the client script. A SLIM placeholder can omit those instances; the count alone does not establish that an accessory is loose or incorrectly rendered.

The game itself does not need WinDivert. Testing the existing receive-side proxy still requires its redirector to be available; this lab does not bypass Windows security blocking that driver.

Sources: [Roblox SLIM documentation](https://create.roblox.com/docs/workspace/streaming/slim), [Workspace settings](https://create.roblox.com/docs/reference/engine/classes/Workspace), [ModelLevelOfDetail](https://create.roblox.com/docs/reference/engine/enums/ModelLevelOfDetail).

## R6 comparison

`prepare_slim_outfit_tests.py --local-copy --rig R6 --output diagnostics/r6-avatar-lab/OutfitMotionTests.rbxmx` creates an isolated R6 comparison harness. Its initializer uses a supported R6 StarterCharacter and checks the runtime rig explicitly. It never changes the published SLIM place or the account's saved avatar. R6 motion results do not verify cloud SLIM or proxy delivery.

The report separates `motionPassed` from resource preload completion. A preloader timeout can leave the overall result inconclusive even when all accessory sockets remain aligned during movement and respawn. Full phase results are returned through StudioTestService so they remain available when individual Output log lines are truncated.
