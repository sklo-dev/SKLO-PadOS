# SPDX-License-Identifier: GPL-2.0-or-later
"""Local launcher tests; all subprocess calls are fakes."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, Future
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

SHELL=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SHELL))
from launcher import Launcher, installed_settings, workspace_name

CONFIG=json.loads((SHELL/"tests/legacy-shell.json").read_text())
TERM=CONFIG["apps"][0]
FILES=CONFIG["apps"][1]


def tree(*ids):
    return {"type":"root","nodes":[{"nodes":[],"floating_nodes":[
        {"id":n,"app_id":name,"nodes":[]} for n,name in ids]}]}


def workspace(name, *windows):
    return {"type": "workspace", "name": name, "floating_nodes": list(windows)}


def workspace_tree(*workspaces):
    return {"type": "root", "nodes": list(workspaces)}


HOME = workspace("дім", {"id": 1, "app_id": "shell", "focused": True})
TERMINAL = workspace("Термінал", {"id": 42, "app_id": TERM["app_id"], "focused": True})
SWITCH_HOME = 'workspace --no-auto-back-and-forth "дім"'
SWITCH_TERMINAL = 'workspace --no-auto-back-and-forth "Термінал"'


class Fixture:
    def __init__(self, trees):
        self.trees=list(trees)
        self.calls=[]
        self.logs=[]
        self.now=0
        self.fail=None
        self.child=Mock()
        self.child.poll.return_value=None
        self.spawn=Mock(return_value=self.child)
        self.launcher=Launcher(self.run,self.spawn,lambda cmd:"/fixture/"+cmd,
                               lambda:self.now,self.sleep,self.logs.append,ipc_request=self.ipc_request)

    def sleep(self,s):
        self.now+=s

    def run(self,args,**kwargs):
        self.calls.append(args)
        assert kwargs["timeout"]>0
        assert not kwargs.get("shell",False)
        if self.fail=="ipc" and args[0]=="swaymsg":
            raise subprocess.TimeoutExpired(args,2,output="private")
        if args[0]=="dbus-send":
            return SimpleNamespace(returncode=1 if self.fail=="dbus" else 0,stdout="private")
        if "-t" in args:
            value=self.trees.pop(0) if len(self.trees)>1 else self.trees[0]
            return SimpleNamespace(returncode=0,stdout=json.dumps(value))
        return SimpleNamespace(returncode=0,stdout=json.dumps([{"success":self.fail!="command","error":"private"}]))

    def ipc_request(self, kind, payload):
        # Preserve the existing semantic command assertions; runtime IPC uses sockets.
        from sway_ipc import GET_TREE
        if self.fail == "ipc":
            raise TimeoutError("private")
        result = self.run(["swaymsg", "-t", "get_tree"] if kind == GET_TREE
                          else ["swaymsg", "--", payload], timeout=2)
        return json.loads(result.stdout)

    @property
    def commands(self):
        return [a[-1] for a in self.calls if a[0]=="swaymsg" and "--" in a]


class LauncherTests(unittest.TestCase):
    def test_power_menu_restores_workspace_and_previous_focus(self):
        terminal_unfocused = workspace(TERMINAL["name"], {"id": 42, "app_id": TERM["app_id"]})
        terminal_other_focus = workspace(TERMINAL["name"], *terminal_unfocused["floating_nodes"],
                                         {"id": 43, "window": 101, "focused": True})
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(HOME, terminal_unfocused),
                     workspace_tree(terminal_other_focus)])
        launcher = f.launcher
        launcher.show_power_menu(True)
        self.assertTrue(launcher.power_menu_active)
        self.assertEqual(launcher.power_menu_return, (TERMINAL["name"], 42))
        launcher.show_power_menu(False)
        self.assertFalse(launcher.power_menu_active)
        self.assertIsNone(launcher.power_menu_return)
        self.assertEqual(f.commands, [SWITCH_HOME, SWITCH_TERMINAL, "[con_id=42] focus"])

    def test_power_menu_does_not_restore_missing_empty_or_unreadable_workspace(self):
        for after in (workspace_tree(HOME), workspace_tree(HOME, workspace(TERMINAL["name"])), {}):
            with self.subTest(after=after):
                f = Fixture([workspace_tree(TERMINAL), after])
                f.launcher.show_power_menu(True)
                f.launcher.show_power_menu(False)
                self.assertEqual(f.commands, [SWITCH_HOME])
                self.assertIsNone(f.launcher.power_menu_return)

    def test_power_menu_restores_workspace_even_if_former_window_closed(self):
        other_window = {"id": 43, "window": 101}
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(HOME, workspace(TERMINAL["name"], other_window)),
                     workspace_tree(workspace(TERMINAL["name"], {**other_window, "focused": True}))])
        f.launcher.show_power_menu(True)
        f.launcher.show_power_menu(False)
        self.assertEqual(f.commands, [SWITCH_HOME, SWITCH_TERMINAL])

    def test_power_menu_scratchpad_is_not_a_return_target(self):
        scratch = workspace("__i3_scratch", {"id": 42, "focused": True, "pid": 231})
        f = Fixture([workspace_tree(scratch)])
        f.launcher.show_power_menu(True)
        self.assertIsNone(f.launcher.power_menu_return)
        f.launcher.show_power_menu(False)
        self.assertEqual(f.commands, [SWITCH_HOME])

    def test_power_menu_on_home_clears_foreground_intents(self):
        f = Fixture([workspace_tree(HOME)])
        f.launcher.foreground_until[TERM["app_id"]] = 8
        f.launcher.show_power_menu(True)
        self.assertTrue(f.launcher.power_menu_active)
        self.assertFalse(f.launcher.foreground_until)
        self.assertIsNone(f.launcher.power_menu_return)
        f.launcher.show_power_menu(False)
        self.assertEqual(f.commands, [])
        self.assertEqual([(a[0], a[-1]) for a in f.calls],
                         [("swaymsg", "get_tree"), ("dbus-send", "boolean:false")])

    def test_power_open_switches_home_before_hiding_osk_and_close_does_not_show_it(self):
        terminal_unfocused = workspace(TERMINAL["name"], {"id": 42, "app_id": TERM["app_id"]})
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(HOME, terminal_unfocused),
                     workspace_tree(TERMINAL)])
        f.launcher.show_power_menu(True)
        f.launcher.show_power_menu(False)
        hide = ["dbus-send", "--session", "--print-reply", "--reply-timeout=2000",
                "--dest=sm.puri.OSK0", "/sm/puri/OSK0", "sm.puri.OSK0.SetVisible", "boolean:false"]
        self.assertEqual(f.calls[:3], [["swaymsg", "-t", "get_tree"],
                                       ["swaymsg", "--", SWITCH_HOME], hide])
        self.assertEqual([argv for argv in f.calls if argv[0] == "dbus-send"], [hide])
        self.assertEqual(f.commands, [SWITCH_HOME, SWITCH_TERMINAL])

    def test_external_home_focus_hides_osk_once_and_ignores_stale_event(self):
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(HOME)])
        launcher = f.launcher
        self.assertFalse(launcher.workspace_focus_changed("дім"))  # Stale focus notification.
        self.assertEqual(f.calls, [["swaymsg", "-t", "get_tree"]])
        launcher.workspace_focus_changed(TERMINAL["name"])
        self.assertTrue(launcher.workspace_focus_changed("дім"))  # Four-finger swipe in the compositor.
        launcher.workspace_focus_changed("дім")
        launcher.return_home(workspace_tree(HOME))  # Regular observation of the same workspace.
        self.assertEqual([(a[0], a[-1]) for a in f.calls],
                         [("swaymsg", "get_tree"), ("swaymsg", "get_tree"), ("dbus-send", "boolean:false"),
                          ("swaymsg", "get_tree")])

    def test_home_navigation_switches_even_while_terminal_has_a_window(self):
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(HOME)])
        self.assertTrue(f.launcher.go_home())
        self.assertEqual(f.commands, [SWITCH_HOME])
        self.assertTrue(f.launcher.go_home())
        self.assertEqual(f.commands, [SWITCH_HOME])
        self.assertEqual([a[-1] for a in f.calls if a[0]=="dbus-send"], ["boolean:false","boolean:false"])

    def test_late_home_tick_does_not_cancel_new_launch_or_focus(self):
        terminal_unfocused = workspace(TERMINAL["name"], {"id": 42, "app_id": TERM["app_id"]})
        f = Fixture([workspace_tree(HOME, terminal_unfocused), workspace_tree(TERMINAL)])
        launcher = f.launcher
        f.now = 12  # The worker is already delayed relative to the socket.
        self.assertTrue(launcher.workspace_focus_changed("дім", 10))
        self.assertTrue(launcher.begin_launch(TERM))
        launcher.workspace_focus_changed(TERMINAL["name"], 10.1)
        launcher.foreground_until["another-app"] = 20
        before = list(f.calls)
        f.now = 15
        self.assertFalse(launcher.go_home(10.3))
        self.assertEqual(f.calls, before)
        self.assertEqual(launcher.foreground_until, {"another-app": 20})
        # A later independent tick can still return from the application.
        self.assertTrue(launcher.go_home(15))
        self.assertEqual(f.commands, ["[con_id=42] focus", SWITCH_HOME])

    def test_tick_first_pairs_workspace_event_with_the_actual_switch_time(self):
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(HOME)])
        f.now = 15
        self.assertTrue(f.launcher.go_home(10))
        before = list(f.calls)
        self.assertFalse(f.launcher.workspace_focus_changed("дім", 15.1))
        self.assertEqual(f.calls, before)

    def test_workspace_notification_queued_behind_a_launch_still_pairs(self):
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(TERMINAL)])
        self.assertFalse(f.launcher.workspace_focus_changed("дім", 10))
        self.assertFalse(f.launcher.go_home(10.3))
        self.assertFalse(f.commands)
        # A separate transition followed by a tick outside the pairing window.
        self.assertFalse(f.launcher.workspace_focus_changed("дім", 11))
        self.assertTrue(f.launcher.go_home(11.6))
        self.assertEqual(f.commands, [SWITCH_HOME])

    def test_power_modal_ignores_home_and_manual_osk(self):
        f = Fixture([workspace_tree(HOME)])
        f.launcher.power_menu_active = True
        self.assertFalse(f.launcher.go_home())
        self.assertFalse(f.launcher.workspace_focus_changed("дім"))
        f.launcher.toggle_keyboard()
        self.assertFalse(f.calls)

    def test_home_restores_only_the_shell_surface_border_and_fullscreen(self):
        own = {"id": 14, "app_id": "python3", "pid": os.getpid(),
               "border": "normal", "fullscreen_mode": 0, "focused": True}
        foreign = {**own, "id": 22, "pid": os.getpid() + 1, "focused": False}
        f = Fixture([workspace_tree(workspace("дім", own, foreign))])
        self.assertTrue(f.launcher.workspace_focus_changed("дім"))
        self.assertEqual(f.commands, ["[con_id=14] border none; [con_id=14] fullscreen enable"])
        f.launcher.return_home(workspace_tree(workspace(
            "дім", {**own, "border": "none", "fullscreen_mode": 1}, foreign)))
        self.assertEqual(len(f.commands), 1)

    def test_home_does_not_fullscreen_its_window_over_a_focused_dialog(self):
        own = {"id": 14, "app_id": "python3", "pid": os.getpid(),
               "border": "normal", "fullscreen_mode": 0, "focused": False}
        dialog = {"id": 22, "app_id": "polkit", "pid": os.getpid()+1, "focused": True}
        f = Fixture([workspace_tree(workspace("дім", own, dialog))])
        f.launcher.return_home(f.trees[0])
        self.assertTrue(f.launcher.workspace_focus_changed("дім"))
        self.assertFalse(f.commands)

    def test_pending_foreground_placement_does_not_use_stale_home_focus(self):
        from dock_model import RunningOrder

        own = {"id": 14, "app_id": "python3", "pid": os.getpid(),
               "border": "normal", "fullscreen_mode": 0, "focused": True}
        terminal = {"id": 42, "app_id": TERM["app_id"], "focused": False}
        f = Fixture([workspace_tree(workspace("дім", own))])
        self.assertTrue(f.launcher.begin_launch(TERM))
        f.trees = [workspace_tree(workspace("дім", own, terminal))]
        self.assertEqual(f.launcher.observe(RunningOrder([TERM["app_id"]])), [TERM["app_id"]])
        self.assertEqual(len(f.commands), 1)
        self.assertTrue(f.commands[0].endswith("[con_id=42] focus"))
        self.assertEqual([a[-1] for a in f.calls if a[0]=="dbus-send"], ["boolean:true"])
        self.assertFalse(f.launcher.home_focused)

    def test_pending_background_move_rechecks_current_workspace_after_placement(self):
        from dock_model import RunningOrder

        f = Fixture([workspace_tree(HOME)])
        self.assertTrue(f.launcher.begin_launch(TERM))
        f.launcher.foreground_until.clear()
        terminal = {"id": 42, "app_id": TERM["app_id"], "focused": False}
        f.trees = [workspace_tree({**workspace("порожній", terminal), "focused": True}),
                   workspace_tree({**workspace("порожній"), "focused": True})]
        f.launcher.observe(RunningOrder([TERM["app_id"]]))
        self.assertEqual(len(f.commands), 2)
        self.assertIn("[con_id=42] move container", f.commands[0])
        self.assertEqual(f.commands[1], 'workspace "дім"')

    def test_manual_osk_toggle_in_terminal_reads_its_real_state_and_ignores_home(self):
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(TERMINAL), workspace_tree(HOME)])
        calls = []

        def run(argv, **kwargs):
            calls.append(argv)
            state = "false" if len(calls) == 1 else "true"
            return SimpleNamespace(returncode=0, stdout=f"method return\n   variant       boolean {state}\n")

        f.launcher.run = run
        f.launcher.toggle_keyboard()
        f.launcher.toggle_keyboard()
        f.launcher.toggle_keyboard()
        self.assertEqual([argv[-1] for argv in calls],
                         ["string:Visible", "boolean:true", "string:Visible", "boolean:false"])

    def test_manual_osk_toggle_with_invalid_or_failed_read_does_not_set_visibility(self):
        for returncode, output in ((0, "variant string false"), (1, "variant boolean false")):
            with self.subTest(returncode=returncode):
                f = Fixture([workspace_tree(TERMINAL)])
                f.launcher.run = Mock(return_value=SimpleNamespace(returncode=returncode, stdout=output))
                f.launcher.toggle_keyboard()
                f.launcher.run.assert_called_once()
                self.assertEqual(f.launcher.run.call_args.args[0][-1], "string:Visible")
                self.assertTrue(f.logs)

    def test_poll_hides_osk_when_sway_already_returned_home_after_close(self):
        from dock_model import RunningOrder

        f = Fixture([workspace_tree(TERMINAL), workspace_tree(HOME)])
        order = RunningOrder([TERM["app_id"]])
        for _ in range(3):
            f.launcher.observe(order)
        self.assertFalse(f.commands)
        self.assertEqual([a[-1] for a in f.calls if a[0] == "dbus-send"], ["boolean:false"])

    def test_power_menu_reopen_returns_home_without_replacing_saved_focus(self):
        files = workspace(FILES["name"], {"id": 51, "app_id": FILES["app_id"], "focused": True})
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(files)])
        f.launcher.show_power_menu(True)
        f.launcher.foreground_until[FILES["app_id"]] = 8
        f.launcher.show_power_menu(True)
        self.assertEqual(f.commands, [SWITCH_HOME, SWITCH_HOME])
        self.assertEqual(f.launcher.power_menu_return, (TERMINAL["name"], 42))
        self.assertFalse(f.launcher.foreground_until)

    def test_power_menu_rejects_launch_and_focus_queued_behind_open(self):
        from main import LaunchRequests

        f = Fixture([workspace_tree(HOME)])
        launcher = f.launcher
        launcher.pending[TERM["app_id"]] = (f.child, 60)
        queued = threading.Event()
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(queued.wait, 2)
            try:
                opened = executor.submit(launcher.show_power_menu, True)
                requests = LaunchRequests(launcher, executor, {TERM["app_id"]: TERM})
                requests.launch_requested(TERM["app_id"])
                launch = requests.launch_future
                requests.focus_requested(TERM["app_id"])
                repeat = requests.launch_future
                focus = executor.submit(launcher.focus_existing, TERM)
                focus_window = executor.submit(launcher.focus_window, TERM, "42")
                self.assertIsNot(launch, repeat)
            finally:
                queued.set()
            opened.result(1)
            for operation in (launch, repeat, focus, focus_window):
                self.assertIs(operation.result(1), False)
        self.assertEqual([(a[0], a[-1]) for a in f.calls],
                         [("swaymsg", "get_tree"), ("dbus-send", "boolean:false")])
        self.assertFalse(launcher.foreground_until)
        f.spawn.assert_not_called()

    def test_power_menu_close_allows_launch_and_focus_again(self):
        f = Fixture([workspace_tree(HOME, TERMINAL)])
        launcher = f.launcher
        launcher.show_power_menu(True)
        self.assertFalse(launcher.begin_launch(FILES))
        self.assertFalse(launcher.focus_existing(TERM))
        f.spawn.assert_not_called()

        launcher.show_power_menu(False)
        self.assertTrue(launcher.begin_launch(FILES))
        f.spawn.assert_called_once()
        self.assertTrue(launcher.focus_existing(TERM))
        self.assertEqual(f.commands[-1], "[con_id=42] focus")

    def test_only_installed_configured_apps(self):
        actual=installed_settings(CONFIG,lambda name:"/bin/"+name if name=="qterminal" else None)
        self.assertEqual([a["app_id"] for a in actual["apps"]],["qterminal"])
        self.assertEqual([a["app_id"] for a in actual["dock"]["apps"]],["qterminal"])
        self.assertEqual(len(CONFIG["apps"]),2)

    def test_new_terminal_argv_workspace_tiled_and_keyboard(self):
        f=Fixture([tree(),tree((42,"qterminal"))])
        f.launcher.home_focused=True
        app=copy.deepcopy(TERM)
        app["name"] = "Інша назва QTerminal"
        args=["a b","; touch /forbidden", "$(literal)", "'\"\\|&"]
        app["command"]=["qterminal",*args]
        self.assertTrue(f.launcher.launch(app))
        self.assertFalse(f.launcher.home_focused)
        self.assertEqual(f.spawn.call_args.args[0],["/fixture/qterminal",*args])
        self.assertIs(f.spawn.call_args.kwargs["shell"],False)
        self.assertEqual(f.commands,[
            '[con_id=42] move container to workspace "Інша назва QTerminal"; [con_id=42] border none; [con_id=42] fullscreen disable; [con_id=42] floating disable; [con_id=42] focus'])
        self.assertEqual(f.calls[-1],["dbus-send","--session","--print-reply","--reply-timeout=2000",
                         "--dest=sm.puri.OSK0","/sm/puri/OSK0","sm.puri.OSK0.SetVisible","boolean:true"])

    def test_existing_focus_exact_id_keyboard_no_spawn(self):
        f=Fixture([tree((10,"qterminal-extra"),(11,"qterminal"))])
        self.assertTrue(f.launcher.launch(TERM))
        self.assertEqual(f.commands,["[con_id=11] focus"])
        self.assertEqual(f.calls[-1][0],"dbus-send")
        f.spawn.assert_not_called()

    def test_files_no_keyboard(self):
        f=Fixture([tree(),tree((51,"pcmanfm-qt"))])
        self.assertTrue(f.launcher.launch(FILES))
        self.assertFalse(any(c[0]=="dbus-send" for c in f.calls))

    def test_repeated_tap_does_not_duplicate_pending_and_late_window_is_placed(self):
        f=Fixture([tree()])
        f.launcher.opening_s=.4
        self.assertFalse(f.launcher.launch(TERM))
        self.assertFalse(f.launcher.launch(TERM))
        f.spawn.assert_called_once()
        f.trees=[tree((42,"qterminal"))]
        self.assertTrue(f.launcher.launch(TERM))
        self.assertIn('move container to workspace "Термінал"',f.commands[-1])
        self.assertTrue(f.launcher.launch(TERM))
        self.assertEqual(f.commands[-1],"[con_id=42] focus")
        f.spawn.assert_called_once()

    def test_ipc_failure_no_spawn_no_private_content(self):
        f=Fixture([tree()]);f.fail="ipc"
        self.assertFalse(f.launcher.launch(TERM))
        f.spawn.assert_not_called()
        self.assertNotIn("private"," ".join(f.logs))

    def test_ipc_failure_logs_once_until_recovery(self):
        f=Fixture([tree()]);f.fail="ipc"
        for _ in range(3):
            self.assertFalse(f.launcher.command('workspace "дім"'))
            self.assertEqual(f.launcher.find("qterminal"),(False,None))
        self.assertEqual(len(f.logs),1)
        f.fail=None
        self.assertTrue(f.launcher.command('workspace "дім"'))
        f.fail="ipc"
        self.assertFalse(f.launcher.command('workspace "дім"'))
        self.assertEqual(len(f.logs),2)

    def test_invalid_tree_no_spawn(self):
        f=Fixture([{}])
        self.assertFalse(f.launcher.launch(TERM))
        f.spawn.assert_not_called()

    def test_command_error_no_spawn(self):
        f=Fixture([tree((42,"qterminal"))]);f.fail="command"
        self.assertFalse(f.launcher.launch(TERM))
        f.spawn.assert_not_called()
        self.assertNotIn("private"," ".join(f.logs))

    def test_dbus_failure_is_nonfatal(self):
        f=Fixture([tree((42,"qterminal"))]);f.fail="dbus"
        self.assertTrue(f.launcher.launch(TERM))
        self.assertIn("клавіатура"," ".join(f.logs))
        self.assertNotIn("private"," ".join(f.logs))
        f.spawn.assert_not_called()

    def test_spawn_failure_and_missing_executable(self):
        f=Fixture([tree()])
        f.spawn.side_effect=OSError("private command")
        self.assertFalse(f.launcher.launch(TERM))
        self.assertNotIn("private"," ".join(f.logs))
        f=Fixture([tree()])
        f.launcher.which=lambda name:None
        self.assertFalse(f.launcher.launch(TERM))
        self.assertEqual(f.commands,['workspace "дім"'])
        f.spawn.assert_not_called()

    def test_no_workspace_before_spawn_and_home_on_failure(self):
        f=Fixture([tree()])
        def fail(*args, **kwargs):
            self.assertEqual(f.commands, [])
            raise OSError("private")
        f.spawn.side_effect=fail
        self.assertFalse(f.launcher.launch(TERM))
        self.assertEqual(f.commands, ['workspace "дім"'])
        f=Fixture([tree()])
        f.launcher.opening_s=.2
        self.assertFalse(f.launcher.launch(TERM))
        self.assertEqual(f.commands, ['workspace "дім"'])

    def test_new_window_placement_failure_returns_home_without_keyboard(self):
        f=Fixture([tree(),tree((42,"qterminal"))]);f.fail="command"
        self.assertFalse(f.launcher.launch(TERM))
        f.spawn.assert_called_once()
        self.assertIn('[con_id=42] move container to workspace',f.commands[0])
        self.assertEqual(f.commands[-1],'workspace "дім"')
        self.assertFalse(any(c[0]=="dbus-send" for c in f.calls))

    def test_crash_interrupts_wait_clears_pending_and_allows_retry(self):
        f=Fixture([tree()])
        f.child.poll.side_effect=lambda: 7 if f.now>=.2 else None
        self.assertFalse(f.launcher.launch(TERM))
        self.assertEqual(f.now,.2)
        self.assertNotIn(TERM["app_id"], f.launcher.pending)
        self.assertEqual(f.commands, ['workspace "дім"'])
        self.assertTrue(any("кодом 7" in m for m in f.logs))
        f.child.poll.side_effect=None
        f.child.poll.return_value=None
        f.trees=[tree(), tree((42,"qterminal"))]
        self.assertTrue(f.launcher.launch(TERM))
        self.assertEqual(f.spawn.call_count,2)

    def test_pending_crash_after_timeout_allows_immediate_retry(self):
        f=Fixture([tree()]);f.launcher.opening_s=0
        self.assertFalse(f.launcher.launch(TERM))
        f.child.poll.return_value=1
        self.assertFalse(f.launcher.launch(TERM))
        self.assertEqual(f.spawn.call_count,2)
        self.assertNotIn(TERM["app_id"], f.launcher.pending)

    def test_grace_only_for_successful_delegation(self):
        f=Fixture([tree()]);f.launcher.opening_s=0
        f.child.poll.return_value=0
        self.assertFalse(f.launcher.launch(FILES))
        f.now=f.launcher.grace_s-.1
        self.assertFalse(f.launcher.launch(FILES))
        f.spawn.assert_called_once()
        f.now=f.launcher.grace_s+.1
        self.assertFalse(f.launcher.launch(FILES))
        self.assertEqual(f.spawn.call_count,2)
        f.child.poll.return_value=None
        f.now+=100
        self.assertFalse(f.launcher.launch(FILES))
        self.assertEqual(f.spawn.call_count,3)

    def test_reap_collects_exited_children_only(self):
        f=Fixture([tree()])
        exited=[Mock(),Mock()]
        for child,code in zip(exited,(0,3)):
            child.poll.return_value=code
        f.launcher.children=[exited[0], f.child, exited[1]]
        f.launcher.reap()
        self.assertEqual(f.launcher.children,[f.child])
        for child in exited+[f.child]:
            child.poll.assert_called_once()

    def test_stop_interrupts_real_wait_and_executor_shutdown(self):
        f=Fixture([tree()])
        waiting=threading.Event()
        launcher=Launcher(f.run,f.spawn,lambda cmd:"/fixture/"+cmd,ipc_request=f.ipc_request)
        def wait(seconds):
            waiting.set()
            return launcher.stopping.wait(seconds)
        launcher.sleep=wait
        launcher.opening_s=30
        executor=ThreadPoolExecutor(max_workers=1)
        future=executor.submit(launcher.launch,TERM)
        try:
            self.assertTrue(waiting.wait(2))
        finally:
            start=time.monotonic()
            launcher.stop()
            executor.shutdown(wait=True,cancel_futures=True)
        self.assertLess(time.monotonic()-start,1)
        self.assertFalse(future.result())
        self.assertFalse(launcher.launch(TERM))
        f.spawn.assert_called_once()

    def test_main_requests_queue_tap_during_observation(self):
        from main import LaunchRequests
        launcher=Mock()
        entered, release = threading.Event(), threading.Event()
        def observe():
            entered.set()
            release.wait(2)
        with ThreadPoolExecutor(max_workers=1) as executor:
            snapshot=executor.submit(observe)
            self.assertTrue(entered.wait(1))
            requests=LaunchRequests(launcher,executor,{TERM["app_id"]:TERM})
            requests.launch_requested("unknown")
            requests.launch_requested(TERM["app_id"])
            self.assertIsNotNone(requests.launch_future)
            self.assertFalse(requests.launch_future.done())
            requests.launch_requested(TERM["app_id"])
            release.set()
            requests.launch_future.result(1)
        launcher.begin_launch.assert_called_once_with(TERM)
        launcher.repeat_open.assert_called_once_with(TERM)

    def test_workspace_quoted(self):
        self.assertEqual(workspace_name('A "B"; C\\D'),'"A \\"B\\"; C\\\\D"')


if __name__=="__main__":
    unittest.main()


class Osk019Tests(unittest.TestCase):
    def test_new_mode_hides_instead_of_legacy_auto_show(self):
        f=Fixture([tree((42,TERM["app_id"]))])
        f.launcher.suppress_osk=True
        self.assertTrue(f.launcher.launch(TERM))
        self.assertEqual([a[-1] for a in f.calls if a[0]=="dbus-send"],["boolean:false"])
        f.launcher.hide_after_focus(f.now)
        self.assertEqual([a[-1] for a in f.calls if a[0]=="dbus-send"],["boolean:false"])
        f.now=2
        f.launcher.hide_after_focus(0)
        self.assertEqual([a[-1] for a in f.calls if a[0]=="dbus-send"],["boolean:false"])
        f.launcher.hide_after_focus(2)
        self.assertEqual([a[-1] for a in f.calls if a[0]=="dbus-send"],["boolean:false","boolean:false"])

    def test_modal_blocks_manual_keyboard(self):
        f=Fixture([workspace_tree(TERMINAL)])
        f.launcher.layered=True
        f.launcher.suppress_osk=True
        f.launcher.show_power_menu(True)
        before=list(f.calls)
        f.launcher.toggle_keyboard()
        self.assertEqual(f.calls,before)
        self.assertTrue(f.launcher.power_menu_active)

    def test_focus_hide_merges_events_during_the_dbus_call(self):
        f = Fixture([])
        f.launcher.suppress_osk = True
        f.now = 1

        def slow_reply(args, **kwargs):
            self.assertIn("--reply-timeout=150", args)
            self.assertEqual(kwargs["timeout"], .2)
            f.now = 1.15
            return subprocess.CompletedProcess(args, 0)

        with patch.object(f.launcher, "run", side_effect=slow_reply) as call:
            f.launcher.hide_after_focus(1)
            self.assertEqual(f.launcher._last_osk_hide, 1.15)
            f.launcher.hide_after_focus(1.1)
            self.assertEqual(call.call_count, 1)
