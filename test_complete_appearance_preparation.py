import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch,Mock

import prepare_game_skin_test as preparation
import game_skin_relay
import auto_game_skins


class CompleteAppearancePreparationTests(unittest.TestCase):
    def run_preparation(self,root,unsupported=(),deferred=(),arm=True):
        capture=root/'capture';capture.mkdir()
        for name in ('packets.hex','metadata.jsonl'):(capture/name).write_text('')
        result={'prepared_plan':{'enabled':False},'added_accessories':[{'asset_id':111}],
            'unsupported_selected_assets':list(unsupported),'deferred_model_assets':list(deferred)}
        transport={'client_hello_reassembled':True,'matching_keylog_labels':['SERVER_TRAFFIC_SECRET_0'],
            'authenticated_application_packets':1}
        with patch.object(preparation,'ROOT',root),patch.object(preparation,'decode_transport',return_value=transport), \
             patch.object(preparation,'extract'),patch.object(preparation,'decode_instances',return_value={'own_character_reference':'p:0x123'}), \
             patch.object(preparation,'build',return_value=result),patch.object(preparation,'publish') as publish:
            try:return preparation.prepare(123,arm=arm,expected_capture=capture)
            finally:
                if unsupported or deferred:publish.assert_not_called()

    def test_accessory_candidate_cannot_arm_when_selected_body_is_unsupported(self):
        with tempfile.TemporaryDirectory() as directory:
            unsupported=[{'asset_id':222,'asset_type':79,'reason':'Not implemented'}]
            with self.assertRaises(preparation.IncompleteAppearance) as context:
                self.run_preparation(Path(directory),unsupported=unsupported)
            self.assertEqual(context.exception.unsupported,unsupported)

    def test_missing_models_cannot_turn_emote_or_accessory_changes_into_full_outfit_readiness(self):
        with tempfile.TemporaryDirectory() as directory,self.assertRaises(preparation.IncompleteAppearance) as context:
            self.run_preparation(Path(directory),deferred=[333])
        self.assertEqual(context.exception.deferred,[333])

    def test_offline_partial_inspection_remains_available_and_explicitly_incomplete(self):
        with tempfile.TemporaryDirectory() as directory:
            result=self.run_preparation(Path(directory),unsupported=[{'asset_type':79}],arm=False)
        self.assertFalse(result['armed']);self.assertFalse(result['selected_asset_coverage_complete'])
        self.assertFalse(result['appearance_verified']);self.assertEqual(result['reason'],'incomplete_selected_appearance')

    def test_relay_rejects_previously_armed_incomplete_plan_without_loading_keys(self):
        for details in ({'unsupported_selected_assets':[{'asset_type':79}]},{'deferred_model_assets':[333]}):
            with self.subTest(details=details),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);(root/'diagnostics').mkdir()
                (root/'diagnostics/game-skin-plan.json').write_text(json.dumps({'enabled':True,**details}))
                with patch.object(game_skin_relay,'ROOT',root):
                    relay=game_skin_relay.GameSkinRelay();relay.contexts={False:object()};relay.payloads=[b'partial']
                    message=NS(content=b'original datagram',from_client=False)
                    self.assertEqual(relay.process(NS(),message),message.content)
                    self.assertFalse(relay.plan);self.assertFalse(relay.contexts);self.assertFalse(relay.payloads)
                    status=json.loads((root/'diagnostics/game-skin-status.json').read_text())
                    self.assertEqual(status['phase'],'incomplete_appearance_blocked');self.assertFalse(status['sent'])

    def test_watcher_records_partial_coverage_as_blocked_instead_of_armed(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=root/'diagnostics/game-udp/test';capture.mkdir(parents=True)
            marker=capture/'game-session-marker.json';marker.write_text('{}')
            player=Mock();player.create_time.return_value=100;player.status.return_value='running'
            player.is_running.side_effect=[True,False]
            error=preparation.IncompleteAppearance([{'asset_type':79}],[333])
            with patch.object(auto_game_skins,'ROOT',root),patch.object(auto_game_skins.psutil,'Process',return_value=player), \
                 patch.object(auto_game_skins,'prepare',side_effect=error),patch.object(auto_game_skins.time,'sleep'):
                auto_game_skins.watch(123)
            result=json.loads((capture/'auto-skin-result.json').read_text())
            status=json.loads((root/'diagnostics/game-skin-status.json').read_text())
            self.assertFalse(result['armed']);self.assertFalse(result['selected_asset_coverage_complete'])
            self.assertEqual(result['reason'],'incomplete_selected_appearance')
            self.assertEqual(status['phase'],'incomplete_appearance_blocked');self.assertFalse(status['sent'])

    def test_disabling_a_sent_plan_clears_previous_session_state_and_status(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'diagnostics').mkdir()
            (root/'diagnostics/game-skin-plan.json').write_text(json.dumps({
                'enabled':False,'reason':'waiting_for_new_player_session'}))
            with patch.object(game_skin_relay,'ROOT',root):
                relay=game_skin_relay.GameSkinRelay()
                relay.sent=True;relay.contexts={False:object()};relay.payloads=[b'old packet']
                relay.expected={False:123};relay.batch_index=2;relay.identity='previous session'
                message=NS(content=b'new session datagram',from_client=False)
                self.assertEqual(relay.process(NS(),message),message.content)
                self.assertFalse(relay.sent);self.assertFalse(relay.contexts)
                self.assertFalse(relay.payloads);self.assertFalse(relay.expected)
                self.assertEqual(relay.batch_index,0);self.assertIsNone(relay.identity)
                status=json.loads((root/'diagnostics/game-skin-status.json').read_text())
                self.assertEqual(status['phase'],'disabled')
                self.assertFalse(status['sent']);self.assertFalse(status['appearance_verified'])
                self.assertEqual(status['reason'],'waiting_for_new_player_session')


if __name__=='__main__':unittest.main()
