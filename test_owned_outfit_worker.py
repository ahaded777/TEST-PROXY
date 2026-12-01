import copy
import threading
import time
import unittest
from owned_outfit_worker import Bridge


class OutfitBridgeTests(unittest.TestCase):
    def setUp(self):
        self.bridge=Bridge(serve=False)
        self.first={'fingerprint':'a'*64,'userId':7,'description':{'properties':{'WidthScale':1}}}
    def tearDown(self):self.bridge.close()
    def receipt(self,payload):
        return {'scope':'owned_outfit_sync_write','verified':True,'revision':payload['revision'],
                'fingerprint':payload['fingerprint'],'accountAvatarSaved':False,'placePublished':False,
                'committedAtUnixMs':1000,'verifiedAtUnixMs':1100}
    def test_only_latest_pending_selection_is_delivered_and_caller_cannot_mutate_it(self):
        self.bridge.offer(self.first)
        latest=copy.deepcopy(self.first);latest['fingerprint']='b'*64
        revision=self.bridge.offer(latest);latest['description']['properties']['WidthScale']=99
        payload=self.bridge.next(0,0)['selection']
        self.assertEqual(payload['revision'],revision);self.assertEqual(payload['fingerprint'],'b'*64)
        self.assertEqual(payload['description']['properties']['WidthScale'],1)
        self.assertEqual(self.bridge.next(revision,0),{'idle':True})
    def test_return_to_first_look_gets_a_new_revision(self):
        revisions=[]
        for fingerprint in ('a'*64,'b'*64,'a'*64):
            value=dict(self.first,fingerprint=fingerprint);revisions.append(self.bridge.offer(value))
        self.assertEqual(revisions,sorted(set(revisions)))
        self.assertEqual(self.bridge.next(revisions[-2],0)['selection']['fingerprint'],'a'*64)
    def test_receipt_requires_a_dispatched_exact_selection_and_cannot_claim_account_writes(self):
        self.bridge.offer(self.first);payload=copy.deepcopy(self.bridge.latest)
        with self.assertRaises(ValueError):self.bridge.accept(self.receipt(payload))
        self.bridge.next(0,0);valid=self.receipt(payload)
        for field,value in [('fingerprint','b'*64),('revision',True),('revision',999),('verified',False),
                            ('accountAvatarSaved',True),('placePublished',True),('committedAtUnixMs',float('nan'))]:
            changed=dict(valid,**{field:value})
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):self.bridge.accept(changed)
        self.bridge.accept(valid);self.bridge.accept(valid)
        self.assertEqual(len(self.bridge.take_receipts()),1)
    def test_old_inflight_receipt_does_not_discard_a_newer_pending_selection(self):
        self.bridge.offer(self.first);first=self.bridge.next(0,0)['selection']
        revision=self.bridge.offer(dict(self.first,fingerprint='b'*64))
        self.bridge.accept(self.receipt(first))
        self.assertEqual(self.bridge.next(first['revision'],0)['selection']['revision'],revision)
        self.assertEqual(self.bridge.take_receipts()[0][1]['fingerprint'],'a'*64)
    def test_pausing_for_invalid_account_does_not_serve_stale_selection(self):
        self.bridge.offer(self.first);self.bridge.pause()
        self.assertEqual(self.bridge.next(0,0),{'idle':True})
    def test_shutdown_wakes_an_idle_long_poll(self):
        answers=[];thread=threading.Thread(target=lambda:answers.append(self.bridge.next(0,10)))
        thread.start();self.bridge.close();thread.join(1)
        self.assertFalse(thread.is_alive());self.assertEqual(answers,[{'stop':True}])


if __name__=='__main__':unittest.main()
