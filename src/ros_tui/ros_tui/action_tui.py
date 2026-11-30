# SPDX-License-Identifier: GPL-3.0
# Copyright (c) 2026, João Turra

from textual.app import ComposeResult
from textual.containers import Container, Horizontal, VerticalScroll
from textual.widgets import (
    Button,
    Label,
    ListItem,
    ListView,
    RichLog,
    Static,
    TabPane,
    TextArea,
)

from ros_tui.ros_handler import ActionEvent, ActionEventKind, ActionGoal, ActionInfo, ROS2Handler

ACTIONS_TAB_ID: str = "actions-tab"
CLOSE_BTN_ID: str = f"{ACTIONS_TAB_ID}-close"
REFRESH_BTN_ID: str = f"{ACTIONS_TAB_ID}-refresh"
LAYOUT_ID: str = f"{ACTIONS_TAB_ID}-layout"
SIDEBAR_ID: str = f"{ACTIONS_TAB_ID}-sidebar"
ACTION_LIST_ID: str = f"{ACTIONS_TAB_ID}-list"
DETAILS_ID: str = f"{ACTIONS_TAB_ID}-details"
EMPTY_ID: str = f"{ACTIONS_TAB_ID}-empty"
TYPE_ID: str = f"{ACTIONS_TAB_ID}-type"
GOAL_EDITOR_ID: str = f"{ACTIONS_TAB_ID}-goal"
BUTTONS_ID: str = f"{ACTIONS_TAB_ID}-buttons"
SEND_BTN_ID: str = f"{ACTIONS_TAB_ID}-send"
CANCEL_BTN_ID: str = f"{ACTIONS_TAB_ID}-cancel"
RESET_BTN_ID: str = f"{ACTIONS_TAB_ID}-reset"
STATUS_ID: str = f"{ACTIONS_TAB_ID}-status"
FEEDBACK_ID: str = f"{ACTIONS_TAB_ID}-feedback"
RESULT_ID: str = f"{ACTIONS_TAB_ID}-result"

RESULT_SEVERITY = {
    "succeeded": "information",
    "canceled": "warning",
}


class ActionListItem(ListItem):
    def __init__(self, action_info: ActionInfo) -> None:
        super().__init__(Label(action_info.name, markup=False))
        self.action_info = action_info


class ActionsTab(TabPane):
    DEFAULT_CSS = """
    #actions-tab-layout {
        width: 1fr;
        height: 1fr;
    }

    #actions-tab-sidebar {
        width: 25%;
        height: 1fr;
        padding: 1;
    }

    #actions-tab-close,
    #actions-tab-refresh {
        width: 100%;
        margin: 0 0 1 0;
    }

    #actions-tab-list {
        width: 100%;
        height: 1fr;
    }

    #actions-tab-details {
        width: 75%;
        height: 1fr;
        border: ascii #FFFFFF;
        padding: 1;
    }

    #actions-tab-empty,
    #actions-tab-type,
    .actions-section {
        color: $text-muted;
    }

    .actions-section {
        margin: 1 0 0 0;
    }

    #actions-tab-goal {
        height: 10;
    }

    #actions-tab-buttons {
        height: auto;
        margin: 1 0 0 0;
    }

    #actions-tab-buttons Button {
        margin: 0 1 0 0;
    }

    #actions-tab-feedback {
        height: 12;
        border: round $panel;
    }

    #actions-tab-result {
        height: auto;
    }
    """

    def __init__(self, ros_handler: ROS2Handler) -> None:
        super().__init__(id=ACTIONS_TAB_ID, title="Actions")
        self.handler = ros_handler
        self.selected_action: ActionInfo | None = None
        self.goal_template = ""
        self.active_goal: ActionGoal | None = None
        self.feedback_count = 0

    def compose(self) -> ComposeResult:
        with Horizontal(id=LAYOUT_ID):
            with Container(id=SIDEBAR_ID):
                yield Button("Close Actions", id=CLOSE_BTN_ID, compact=True)
                yield Button("Refresh Actions", id=REFRESH_BTN_ID, compact=True)
                yield ListView(id=ACTION_LIST_ID)
            with VerticalScroll(id=DETAILS_ID):
                yield Static("Select an action to send a goal.", id=EMPTY_ID)

    async def on_mount(self) -> None:
        await self.refresh_action_list()

    def on_unmount(self) -> None:
        if self._goal_running():
            self.active_goal.cancel()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == REFRESH_BTN_ID:
            await self.refresh_action_list()
        elif event.button.id == SEND_BTN_ID:
            self.send_goal()
        elif event.button.id == CANCEL_BTN_ID:
            self.cancel_goal()
        elif event.button.id == RESET_BTN_ID:
            self.query_one(f"#{GOAL_EDITOR_ID}", TextArea).load_text(self.goal_template)

    async def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id != ACTION_LIST_ID or not isinstance(event.item, ActionListItem):
            return

        if self._goal_running():
            self.app.notify(
                "Cancel or wait for the running goal before switching actions.",
                severity="warning",
            )
            return

        await self.show_action(event.item.action_info)

    async def refresh_action_list(self) -> None:
        actions = sorted(self.handler.list_actions(), key=lambda action: action.name)
        action_list = self.query_one(f"#{ACTION_LIST_ID}", ListView)
        await action_list.clear()
        await action_list.extend(ActionListItem(action) for action in actions)
        if not actions:
            self.app.notify("No actions found.", title="Actions")

    async def show_action(self, action: ActionInfo) -> None:
        details = self.query_one(f"#{DETAILS_ID}", VerticalScroll)
        await details.remove_children()

        try:
            template = self.handler.goal_template(action.type)
        except ValueError as exc:
            self.selected_action = None
            await details.mount(Static(f"{action.name}: {exc}", id=EMPTY_ID, markup=False))
            return

        self.selected_action = action
        self.goal_template = template
        self.feedback_count = 0
        await details.mount_all([
            Label(action.name, markup=False),
            Label(action.type, id=TYPE_ID, markup=False),
            Static("Goal (YAML)", classes="actions-section"),
            TextArea(template, id=GOAL_EDITOR_ID),
            Horizontal(
                Button("Send Goal", id=SEND_BTN_ID, variant="primary", compact=True),
                Button("Cancel Goal", id=CANCEL_BTN_ID, disabled=True, compact=True),
                Button("Reset", id=RESET_BTN_ID, compact=True),
                id=BUTTONS_ID,
            ),
            Static("Idle", id=STATUS_ID, markup=False),
            Static("Feedback", classes="actions-section"),
            RichLog(id=FEEDBACK_ID, max_lines=500, markup=False, wrap=True),
            Static("Result", classes="actions-section"),
            Static("", id=RESULT_ID, markup=False),
        ])

    def send_goal(self) -> None:
        if self.selected_action is None or self._goal_running():
            return

        action = self.selected_action
        text = self.query_one(f"#{GOAL_EDITOR_ID}", TextArea).text
        try:
            goal = self.handler.build_goal(action.type, text)
        except ValueError as exc:
            self.app.notify(f"Invalid goal: {exc}", title=action.name, severity="error")
            return

        self.feedback_count = 0
        self.query_one(f"#{FEEDBACK_ID}", RichLog).clear()
        self.query_one(f"#{RESULT_ID}", Static).update("")
        self._set_status("Sending goal...")

        action_goal, error = self.handler.send_action_goal(
            action.name, action.type, goal, self._on_action_event
        )
        if action_goal is None:
            self._set_status(f"Failed: {error}")
            self.app.notify(error, title=action.name, severity="error")
            return

        self.active_goal = action_goal
        self._set_running(True)

    def cancel_goal(self) -> None:
        if self._goal_running():
            self.active_goal.cancel()
            self._set_status("Cancel requested...")

    def _on_action_event(self, event: ActionEvent) -> None:
        # Events can still arrive after the tab was closed.
        if not self.is_mounted or self.selected_action is None:
            return

        name = self.selected_action.name
        if event.kind is ActionEventKind.ACCEPTED:
            self._set_status("Goal accepted, running...")
        elif event.kind is ActionEventKind.FEEDBACK:
            self.feedback_count += 1
            self.query_one(f"#{FEEDBACK_ID}", RichLog).write(
                f"# {self.feedback_count}\n{event.text.rstrip()}"
            )
        elif event.kind is ActionEventKind.CANCEL_REJECTED:
            self._set_status("Goal running (cancel refused)")
            self.app.notify(event.text, title=name, severity="warning")
        elif event.kind is ActionEventKind.RESULT:
            self._set_running(False)
            self._set_status(f"Goal {event.status}")
            self.query_one(f"#{RESULT_ID}", Static).update(event.text.rstrip())
            self.app.notify(
                f"Goal {event.status}",
                title=name,
                severity=RESULT_SEVERITY.get(event.status, "error"),
            )
        else:
            self._set_running(False)
            label = "Goal rejected" if event.kind is ActionEventKind.REJECTED else "Error"
            self._set_status(f"{label}: {event.text}")
            self.app.notify(event.text, title=name, severity="error")

    def _goal_running(self) -> bool:
        return self.active_goal is not None and not self.active_goal.done

    def _set_running(self, running: bool) -> None:
        if not running:
            self.active_goal = None
        self.query_one(f"#{SEND_BTN_ID}", Button).disabled = running
        self.query_one(f"#{CANCEL_BTN_ID}", Button).disabled = not running

    def _set_status(self, text: str) -> None:
        self.query_one(f"#{STATUS_ID}", Static).update(text)
