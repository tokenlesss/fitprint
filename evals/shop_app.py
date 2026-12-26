"""A small program that fails, for the traceback questions."""

import json


class ImportFailed(Exception):
    pass


def read_price(line):
    return json.loads(line)["price"]


def total_basket(lines, position=0):
    if position == len(lines):
        return 0
    return read_price(lines[position]) + total_basket(lines, position + 1)


def import_order(order):
    try:
        return total_basket(order["lines"])
    except ValueError as error:
        raise ImportFailed(f"order {order['id']} has an unreadable line") from error


def nightly_import(orders):
    try:
        return [import_order(order) for order in orders]
    except ImportFailed as error:
        raise RuntimeError("nightly import stopped after 2 orders") from error


def failure():
    good = '{"price": 4}'
    orders = [
        {"id": "A-31", "lines": [good] * 3},
        {"id": "A-32", "lines": [good] * 2},
        {"id": "A-33", "lines": [good] * 9 + ['{"price": oops}'] + [good]},
    ]
    try:
        nightly_import(orders)
    except RuntimeError as error:
        return error
    raise AssertionError
