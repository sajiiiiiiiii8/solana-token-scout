"""Solana address checks. Base58 decoding rejects lookalikes that are the wrong length."""

ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_INDEX = {char: index for index, char in enumerate(ALPHABET)}

WRAPPED_SOL_MINT = "So11111111111111111111111111111111111111112"


def is_solana_address(value: str) -> bool:
    if not isinstance(value, str) or not 32 <= len(value) <= 44:
        return False
    number = 0
    for char in value:
        index = _INDEX.get(char)
        if index is None:
            return False
        number = number * 58 + index
    padding = 0
    for char in value:
        if char == "1":
            padding += 1
        else:
            break
    if number == 0:
        raw = b"\x00" * padding
    else:
        raw = b"\x00" * padding + number.to_bytes((number.bit_length() + 7) // 8, "big")
    return len(raw) == 32
