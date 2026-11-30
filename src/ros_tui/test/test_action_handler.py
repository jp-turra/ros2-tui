# SPDX-License-Identifier: GPL-3.0
# Copyright (c) 2026, João Turra

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from action_msgs.msg import GoalStatus
from example_interfaces.action import Fibonacci
from rclpy.task import Future

from ros_tui import ros_handler
from ros_tui.ros_handler import ActionEvent, ActionEventKind, ActionInfo, ROS2Handler

ACTION = "/fibonacci"
TYPE = "example_interfaces/action/Fibonacci"


class FakeGoalHandle:
    def __init__(self, accepted: bool) -> None:
        self.accepted = accepted
        self.result_future = Future()
        self.cancel_future = Future()
        self.cancel_requests = 0

    def get_result_async(self) -> Future:
        return self.result_future

    def cancel_goal_async(self) -> Future:
        self.cancel_requests += 1
        return self.cancel_future


class FakeActionClient:
    available = True
    instances: list["FakeActionClient"] = []

    def __init__(self, node: Any, action_type: Any, action_name: str) -> None:
        self.action_name = action_name
        self.goal_future = Future()
        self.feedback_callback: Any = None
        FakeActionClient.instances.append(self)

    def wait_for_server(self, timeout_sec: float) -> bool:
        return self.available

    def send_goal_async(self, goal: Any, feedback_callback: Any = None) -> Future:
        self.goal = goal
        self.feedback_callback = feedback_callback
        return self.goal_future


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> type[FakeActionClient]:
    FakeActionClient.available = True
    FakeActionClient.instances = []
    monkeypatch.setattr(ros_handler, "ActionClient", FakeActionClient)
    return FakeActionClient


@pytest.fixture
def handler() -> ROS2Handler:
    return ROS2Handler(MagicMock(), MagicMock())


def test_list_actions(monkeypatch: pytest.MonkeyPatch, handler: ROS2Handler) -> None:
    monkeypatch.setattr(
        ros_handler, "get_action_names_and_types", lambda node: [(ACTION, [TYPE])]
    )
    assert handler.list_actions() == [ActionInfo(ACTION, TYPE)]


def test_goal_template_lists_fields(handler: ROS2Handler) -> None:
    assert "order" in handler.goal_template(TYPE)


def test_build_goal(handler: ROS2Handler) -> None:
    goal = handler.build_goal(TYPE, "order: 5")
    assert isinstance(goal, Fibonacci.Goal)
    assert goal.order == 5


def test_build_goal_empty_uses_defaults(handler: ROS2Handler) -> None:
    assert handler.build_goal(TYPE, "  ").order == 0


@pytest.mark.parametrize("text", ["order: [", "foo: 1", "- 1", "order: abc"])
def test_build_goal_invalid(handler: ROS2Handler, text: str) -> None:
    with pytest.raises(ValueError):
        handler.build_goal(TYPE, text)


def test_unknown_action_type(handler: ROS2Handler) -> None:
    with pytest.raises(ValueError):
        handler.goal_template("no_such_pkg/action/Nope")


def test_send_goal_server_unavailable(
    fake_client: type[FakeActionClient], handler: ROS2Handler
) -> None:
    fake_client.available = False
    events: list[ActionEvent] = []

    goal, error = handler.send_action_goal(ACTION, TYPE, Fibonacci.Goal(order=3), events.append)

    assert goal is None
    assert "unavailable" in error
    assert events == []


def test_send_goal_rejected(fake_client: type[FakeActionClient], handler: ROS2Handler) -> None:
    events: list[ActionEvent] = []
    goal, _ = handler.send_action_goal(ACTION, TYPE, Fibonacci.Goal(order=3), events.append)

    fake_client.instances[0].goal_future.set_result(FakeGoalHandle(accepted=False))

    assert [event.kind for event in events] == [ActionEventKind.REJECTED]
    assert goal is not None and goal.done


def test_send_goal_feedback_and_result(
    fake_client: type[FakeActionClient], handler: ROS2Handler
) -> None:
    events: list[ActionEvent] = []
    goal, _ = handler.send_action_goal(ACTION, TYPE, Fibonacci.Goal(order=3), events.append)
    client = fake_client.instances[0]
    goal_handle = FakeGoalHandle(accepted=True)

    client.goal_future.set_result(goal_handle)
    client.feedback_callback(SimpleNamespace(feedback=Fibonacci.Feedback(sequence=[0, 1])))
    goal_handle.result_future.set_result(
        SimpleNamespace(
            status=GoalStatus.STATUS_SUCCEEDED,
            result=Fibonacci.Result(sequence=[0, 1, 1]),
        )
    )

    assert [event.kind for event in events] == [
        ActionEventKind.ACCEPTED,
        ActionEventKind.FEEDBACK,
        ActionEventKind.RESULT,
    ]
    assert "sequence" in events[1].text
    assert events[2].status == "succeeded"
    assert goal is not None and goal.done


def test_cancel_before_accept_cancels_once_accepted(
    fake_client: type[FakeActionClient], handler: ROS2Handler
) -> None:
    goal, _ = handler.send_action_goal(ACTION, TYPE, Fibonacci.Goal(order=3), lambda event: None)
    assert goal is not None
    goal.cancel()

    goal_handle = FakeGoalHandle(accepted=True)
    fake_client.instances[0].goal_future.set_result(goal_handle)

    assert goal_handle.cancel_requests == 1


def test_cancel_refused(fake_client: type[FakeActionClient], handler: ROS2Handler) -> None:
    events: list[ActionEvent] = []
    goal, _ = handler.send_action_goal(ACTION, TYPE, Fibonacci.Goal(order=3), events.append)
    goal_handle = FakeGoalHandle(accepted=True)
    fake_client.instances[0].goal_future.set_result(goal_handle)

    assert goal is not None
    goal.cancel()
    goal_handle.cancel_future.set_result(SimpleNamespace(goals_canceling=[]))

    assert events[-1].kind is ActionEventKind.CANCEL_REJECTED
    assert not goal.done


def test_action_client_is_reused(fake_client: type[FakeActionClient], handler: ROS2Handler) -> None:
    handler.send_action_goal(ACTION, TYPE, Fibonacci.Goal(), lambda event: None)
    handler.send_action_goal(ACTION, TYPE, Fibonacci.Goal(), lambda event: None)
    assert len(fake_client.instances) == 1
