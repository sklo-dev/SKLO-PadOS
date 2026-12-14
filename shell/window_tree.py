# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure traversal of sway window trees."""
import os


def notification_window(node):
    props=node.get("window_properties")
    return (node.get("window_type")=="notification" or
            (isinstance(props,dict) and (props.get("window_type")=="notification"
                                       or props.get("window_role")=="notification")))



def matching_windows(tree, app_id):
    """Walk both tiled and floating nodes; match exact Wayland app_id."""
    if not isinstance(tree, dict):
        return
    con_id = tree.get("id")
    if (tree.get("pid") != os.getpid() and tree.get("app_id") == app_id
            and type(con_id) is int and con_id > 0 and not notification_window(tree)):
        yield tree
    for key in ("nodes", "floating_nodes"):
        children = tree.get(key, [])
        if isinstance(children, list):
            for child in children:
                yield from matching_windows(child, app_id)


def nodes(tree):
    if not isinstance(tree, dict):
        return
    yield tree
    for key in ("nodes", "floating_nodes"):
        children = tree.get(key, [])
        if isinstance(children, list):
            for child in children:
                yield from nodes(child)




def external_node_identity(node):
    """Only compositor identity; never a window title, text, or other data."""
    if not isinstance(node, dict) or notification_window(node):
        return None
    con_id, app_id = node.get("id"), node.get("app_id")
    pid, window = node.get("pid"), node.get("window")
    if type(con_id) is not int or con_id <= 0 or pid == os.getpid():
        return None
    if isinstance(app_id, str):
        if not 0 < len(app_id) <= 256 or app_id in ("python3", "sklo-shell"):
            return None
    elif type(window) is int and window > 0:
        app_id = ""
    else:
        return None
    return (con_id, app_id, pid if type(pid) is int else None,
            window if type(window) is int else None)
