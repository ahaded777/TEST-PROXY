"""Seed a fresh observed 32-bit game counter when its Initial was not captured."""
def starting_counter(pair,packet,encrypted_offset,known=None):
    if known is not None:return known
    header,truncated=pair.recv.hp.remove(packet,encrypted_offset)
    # Only a full four-byte starting counter is usable without a prior epoch.
    # Shorter encodings still require a previously authenticated counter.
    return truncated&0xffffffff if (header[0]&3)+1==4 else 0
