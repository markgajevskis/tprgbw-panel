"""The messages on the cable. The long ones come from the lamp firmware's own tests."""

import pytest

from panel.modbus import Request

IDENTITY = Request.read(1, 0x0100, 7)
IDENTITY_ANSWER = bytes.fromhex("01030e54500100000012345678000100c08fa8")


def test_a_question_looks_like_the_lamps_expect_it():
    assert IDENTITY.frame == bytes.fromhex("01030100000705f4")


def test_the_answer_is_read_as_numbers():
    assert IDENTITY.values(IDENTITY_ANSWER) == (0x5450, 0x0100, 0, 0x1234, 0x5678, 1, 192)


def test_four_values_for_one_lamp():
    colour = Request.write(1, 0x0110, (1, 515, 65535, 0))
    assert colour.frame == bytes.fromhex("0110011000040800010203ffff00002002")
    assert colour.values(bytes.fromhex("011001100004c1f3")) == ()


@pytest.mark.parametrize("received", [
    b"", IDENTITY_ANSWER[:-1], IDENTITY_ANSWER[:-1] + b"\x00", b"\x02" + IDENTITY_ANSWER[1:], b"\x00" * 40,
])
def test_anything_else_is_no_answer(received):
    assert IDENTITY.values(received) is None


def test_the_answer_is_found_behind_an_echo_and_noise():
    assert IDENTITY.values(IDENTITY.frame + b"\xff\x00" + IDENTITY_ANSWER + b"\x01") == IDENTITY.values(IDENTITY_ANSWER)


def test_an_echo_alone_is_no_answer():
    for request in (IDENTITY, Request.write(1, 0x0110, (1, 515, 65535, 0))):
        assert request.values(request.frame) is None


def test_a_refusal_shows_that_the_lamp_is_there():
    # An older board doesn't know every register. It answers with an error and no values.
    assert Request.read(1, 0x0130, 1).values(bytes.fromhex("018302c0f1")) == ()


def test_the_length_of_the_answer():
    assert IDENTITY.answer_length == len(IDENTITY_ANSWER)
    assert Request.write(1, 0x0110, (0, 0, 0, 0)).answer_length == 8


def test_one_message_with_the_colours_of_all_lamps():
    everyone = Request.colours([(255, 0, 1, 2), (3, 4, 5, 6)])
    assert everyone.frame[:7] == bytes.fromhex("00100200000408")  # to all, 4 registers from 0x0200, 8 bytes
    assert everyone.frame[7:15] == bytes((255, 0, 1, 2, 3, 4, 5, 6))
    assert everyone.answer_length == 0
