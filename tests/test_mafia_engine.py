import unittest
from unittest.mock import patch
import mafia_engine


class FakeBot:
    def __init__(self): self.sent=[]
    def answer_callback(self,*args,**kwargs): return True
    def send_message(self,chat_id,text,**kwargs): self.sent.append((chat_id,text,kwargs))


class MafiaTests(unittest.TestCase):
    def test_role_deal_matches_supported_room_sizes(self):
        for size,expected_mafia in ((6,1),(8,2),(10,3)):
            room={"capacity":size,"players":[{"id":str(i),"name":str(i)} for i in range(size)]}
            roles=mafia_engine._role_deal(room)
            self.assertEqual(len(roles),size)
            self.assertEqual(list(roles.values()).count("mafia"),expected_mafia)
            self.assertEqual(list(roles.values()).count("doctor"),1)
            self.assertEqual(list(roles.values()).count("detective"),1)

    def test_replay_button_does_not_bypass_group_admin_check(self):
        bot=FakeBot()
        callback={"data":"mf:new","id":"cb","from":{"id":55},
                  "message":{"chat":{"id":-4004,"type":"supergroup"}}}
        with patch.object(mafia_engine,"access_status",return_value=(True,None)), \
             patch.object(mafia_engine,"_can_manage_mafia",return_value=False), \
             patch.object(mafia_engine,"create_lobby") as create:
            self.assertTrue(mafia_engine.handle_callback(bot,callback))
        create.assert_not_called()
        self.assertIn("فقط",bot.sent[-1][1])

    def test_private_mafia_command_is_rejected(self):
        bot=FakeBot()
        message={"chat":{"id":55,"type":"private"},"from":{"id":55},"text":"/mafia"}
        self.assertTrue(mafia_engine.handle_message(bot,message))
        self.assertIn("فقط داخل گروه",bot.sent[-1][1])


    def test_start_game_never_locks_group_permissions(self):
        bot=FakeBot()
        players=[{"id":str(i),"name":f"P{i}"} for i in range(6)]
        room={"room_id":"ROOM1","chat_id":"-100","capacity":6,"players":players,
              "roles":{},"alive":[],"state":"lobby","phase":"lobby","round_no":0,
              "votes":{},"actions":{},"deadline":0,"meta":{}}
        roles={str(i):("mafia" if i==0 else "doctor" if i==1 else
                       "detective" if i==2 else "villager") for i in range(6)}
        with patch.object(mafia_engine,"_role_deal",return_value=roles), \
             patch.object(mafia_engine,"_save"), \
             patch.object(mafia_engine,"_photo"), \
             patch.object(mafia_engine,"_prompt_night"), \
             patch.object(mafia_engine,"_lock_group",side_effect=AssertionError("must not lock group")):
            mafia_engine._start_game(bot,room)
        self.assertEqual(room["state"],"playing")
        self.assertEqual(room["phase"],"night")
        self.assertEqual(set(room["alive"]),{str(i) for i in range(6)})

    def test_player_can_leave_mafia_lobby(self):
        bot=FakeBot()
        room={"room_id":"ROOM2","chat_id":"-100","creator_id":"1","capacity":6,
              "state":"lobby","players":[{"id":"1","name":"Host"},{"id":"2","name":"Guest"}]}
        callback={"data":"mf:leave:ROOM2","id":"cb","from":{"id":2}}
        with patch.object(mafia_engine,"_get",return_value=room), \
             patch.object(mafia_engine,"_save"), \
             patch.object(mafia_engine,"_lobby_update") as update:
            self.assertTrue(mafia_engine.handle_callback(bot,callback))
        self.assertEqual([p["id"] for p in room["players"]],["1"])
        update.assert_called_once()

    def test_invalid_mafia_capacity_callback_is_ignored(self):
        bot=FakeBot()
        room={"room_id":"ROOM3","chat_id":"-100","creator_id":"1","capacity":0,
              "state":"choosing","players":[{"id":"1","name":"Host"}]}
        callback={"data":"mf:size:ROOM3:not-a-number","id":"cb","from":{"id":1}}
        with patch.object(mafia_engine,"_get",return_value=room), \
             patch.object(mafia_engine,"_save") as save:
            self.assertTrue(mafia_engine.handle_callback(bot,callback))
        self.assertEqual(room["capacity"],0)
        save.assert_not_called()


    def test_mafia_cannot_target_another_mafia_member(self):
        room={"room_id":"R","roles":{"1":"mafia","2":"mafia","3":"villager"},
              "players":[{"id":"1","name":"A"},{"id":"2","name":"B"},{"id":"3","name":"C"}],
              "alive":["1","2","3"]}
        rows=mafia_engine._target_rows(room,"kill","1")
        self.assertEqual([row[0]["callback_data"] for row in rows],["mf:kill:R:3"])

    def test_duplicate_vote_is_rejected(self):
        bot=FakeBot()
        room={"room_id":"R","state":"playing","phase":"vote","deadline":0,
              "alive":["1","2"],"roles":{"1":"villager","2":"mafia"},
              "votes":{"1":"2"},"actions":{},"players":[{"id":"1"},{"id":"2"}]}
        callback={"data":"mf:vote:R:2","id":"cb","from":{"id":1}}
        with patch.object(mafia_engine,"_get",return_value=room), patch.object(mafia_engine,"_save") as save:
            self.assertTrue(mafia_engine.handle_callback(bot,callback))
        self.assertEqual(room["votes"],{"1":"2"})
        save.assert_not_called()
        self.assertIn("قبلاً ثبت",bot.sent[-1][1])

    def test_expired_phase_callback_is_rejected_and_phase_advanced(self):
        bot=FakeBot()
        room={"room_id":"R","state":"playing","phase":"vote","deadline":1,
              "alive":["1","2"],"roles":{"1":"villager","2":"mafia"},
              "votes":{},"actions":{},"players":[{"id":"1"},{"id":"2"}]}
        callback={"data":"mf:vote:R:2","id":"cb","from":{"id":1}}
        with patch.object(mafia_engine,"_get",return_value=room), patch.object(mafia_engine,"tick") as tick, patch.object(mafia_engine.time,"time",return_value=2):
            self.assertTrue(mafia_engine.handle_callback(bot,callback))
        tick.assert_called_once_with(bot)
        self.assertIn("مهلت",bot.sent[-1][1])
        self.assertEqual(room["votes"],{})


    def test_special_roles_cannot_replace_night_action(self):
        cases = [
            ("kill", "mafia", {"mafia": {"1": "3"}}),
            ("save", "doctor", {"doctor": "3"}),
            ("check", "detective", {"detective": {"actor": "1", "target": "3"}}),
        ]
        for action, role, actions in cases:
            with self.subTest(action=action):
                bot=FakeBot()
                room={"room_id":"R","state":"playing","phase":"night","deadline":9999999999,
                      "alive":["1","2","3"],"roles":{"1":role,"2":"villager","3":"villager"},
                      "votes":{},"actions":actions,"players":[{"id":"1"},{"id":"2"},{"id":"3"}]}
                callback={"data":f"mf:{action}:R:2","id":"cb","from":{"id":1}}
                with patch.object(mafia_engine,"_get",return_value=room), \
                     patch.object(mafia_engine,"_save") as save, \
                     patch.object(mafia_engine.time,"time",return_value=100):
                    self.assertTrue(mafia_engine.handle_callback(bot,callback))
                self.assertEqual(room["actions"],actions)
                save.assert_not_called()
                self.assertIn("قبلاً ثبت",bot.sent[-1][1])


    def test_doctor_save_prevents_night_elimination(self):
        bot=FakeBot()
        room={"room_id":"R","chat_id":"-100","players":[{"id":"1","name":"M"},{"id":"2","name":"D"},{"id":"3","name":"V"}],
              "roles":{"1":"mafia","2":"doctor","3":"villager"},"alive":["1","2","3"],
              "actions":{"mafia":{"1":"3"},"doctor":"3"},"phase":"night","round_no":1,
              "state":"playing","deadline":100,"votes":{},"meta":{}}
        with patch.object(mafia_engine,"_save"), patch.object(mafia_engine,"_photo"), \
             patch.object(mafia_engine,"_end_game") as end, patch.object(mafia_engine.time,"time",return_value=50):
            mafia_engine._finish_night(bot,room)
        self.assertEqual(room["alive"],["1","2","3"])
        self.assertEqual(room["phase"],"day")
        end.assert_not_called()

    def test_night_elimination_advances_to_day(self):
        bot=FakeBot()
        room={"room_id":"R","chat_id":"-100","players":[{"id":"1","name":"M"},{"id":"2","name":"V"},{"id":"3","name":"D"},{"id":"4","name":"V2"}],
              "roles":{"1":"mafia","2":"villager","3":"doctor","4":"villager"},"alive":["1","2","3","4"],
              "actions":{"mafia":{"1":"2"},"doctor":"3"},"phase":"night","round_no":1,
              "state":"playing","deadline":100,"votes":{},"meta":{}}
        with patch.object(mafia_engine,"_save"), patch.object(mafia_engine,"_photo"), \
             patch.object(mafia_engine,"_end_game") as end, patch.object(mafia_engine.time,"time",return_value=50):
            mafia_engine._finish_night(bot,room)
        self.assertEqual(room["alive"],["1","3","4"])
        self.assertEqual(room["phase"],"day")
        end.assert_not_called()

    def test_tied_vote_does_not_eliminate_and_starts_next_night(self):
        bot=FakeBot()
        room={"room_id":"R","chat_id":"-100","players":[{"id":"1","name":"A"},{"id":"2","name":"B"},{"id":"3","name":"C"}],
              "roles":{"1":"mafia","2":"villager","3":"villager"},"alive":["1","2","3"],
              "votes":{"1":"2","2":"3"},"actions":{},"phase":"vote","round_no":1,
              "state":"playing","deadline":100,"meta":{}}
        with patch.object(mafia_engine,"_save"), patch.object(mafia_engine,"_photo"), \
             patch.object(mafia_engine,"_end_game") as end, patch.object(mafia_engine,"_prompt_night") as prompt, \
             patch.object(mafia_engine.time,"time",return_value=50):
            mafia_engine._finish_vote(bot,room)
        self.assertEqual(room["alive"],["1","2","3"])
        self.assertEqual(room["phase"],"night")
        self.assertEqual(room["round_no"],2)
        prompt.assert_called_once_with(bot,room)
        end.assert_not_called()

    def test_mafia_wins_when_team_reaches_parity(self):
        room={"roles":{"1":"mafia","2":"mafia","3":"villager","4":"villager"},"alive":["1","2","3","4"]}
        self.assertEqual(mafia_engine._winner(room),"mafia")


    def test_night_group_reminder_is_sent_only_once_per_player_per_round(self):
        bot=FakeBot()
        room={"room_id":"R","chat_id":"-100","state":"playing","phase":"night",
              "round_no":2,"alive":["1"],"players":[{"id":"1","name":"A"}],"meta":{}}
        message={"chat":{"id":"-100","type":"supergroup"},"from":{"id":1},"text":"سلام"}
        with patch.object(mafia_engine,"_active_for_chat",return_value=room), \
             patch.object(mafia_engine,"_save") as save:
            self.assertTrue(mafia_engine.handle_message(bot,message))
            self.assertTrue(mafia_engine.handle_message(bot,message))
        self.assertEqual(len(bot.sent),1)
        save.assert_called_once_with(room)


if __name__=="__main__":
    unittest.main()
