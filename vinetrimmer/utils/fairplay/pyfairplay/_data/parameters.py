"""Default protocol coordinates and immutable authentication parameters."""
from typing import TypedDict

PLATFORM_HMAC_KEY = bytes.fromhex('b34c9a22c17c815b3d8bde90d124af0663fc4a3a5209dceeba476ef52fe6fbaf')


class AppendedLayout(TypedDict):
    """The coordinates of the appended records."""

    append_body_address: int
    field587_address: int
    aux16: dict[str, int]
    certificate: dict[str, int]
    hash: dict[str, int]
    constructor: dict[str, int]


class Arena(TypedDict):
    """The fixed coordinates of one session."""

    fresh_mix_address: int
    main: dict[str, int]
    appended: AppendedLayout
    license: dict[str, dict[str, int]]


ARENA: Arena = {'fresh_mix_address': 8690664432,
 'main': {'main_body_address': 8691569264},
 'appended': {'append_body_address': 8691431696,
              'field587_address': 123145306095072,
              'aux16': {'output_address': 8691568696},
              'certificate': {'output_address': 8690728560},
              'hash': {'output_address': 8690728608},
              'constructor': {'frame_address': 123145306241808,
                              'context_address': 123145306095440,
                              'work_address': 8691431632,
                              'parent_address': 123145306095216,
                              'iv_address': 123145306095168,
                              'output_address': 8691431520}},
 'license': {'parent': {'parent_address': 123145306095072, 'wipe_counter_address': 123145306074256},
             'media': {'source_address': 8691571296,
                       'table_address': 8691433168,
                       'word_address': 8691789712,
                       'context_address': 8691843680,
                       'parent_address': 123145306095072,
                       'code_rva': 53168}}}
