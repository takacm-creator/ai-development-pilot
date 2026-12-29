def mask_to_prefix(mask: str) -> int:
    if not isinstance(mask, str) or mask == '':
        raise ValueError('mask must be a non-empty text value')

    if any(character not in '0123456789.' for character in mask):
        raise ValueError('mask contains invalid characters')

    parts = mask.split('.')
    if len(parts) != 4:
        raise ValueError('mask must have exactly four parts')

    octets = []
    for part in parts:
        if part == '':
            raise ValueError('mask parts must not be empty')
        if len(part) > 1 and part[0] == '0':
            raise ValueError('mask parts must not have leading zeros')

        value = int(part)
        if value > 255:
            raise ValueError('mask parts must be between 0 and 255')
        octets.append(value)

    prefix = 0
    seen_zero = False
    for octet in octets:
        for shift in range(7, -1, -1):
            bit = (octet >> shift) & 1
            if bit == 1:
                if seen_zero:
                    raise ValueError('mask must have contiguous one bits followed by zero bits')
                prefix += 1
            else:
                seen_zero = True

    return prefix
