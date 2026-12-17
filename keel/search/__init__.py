"""One search over Keel's components and the knowledge it serves (spec 08-search, QD-96, QD-97).

One index (``build.py``: the bundled registry's components and every section of every served doc), built once and
shipped as ``keel/data/search_index.json``, read by one scorer (``score.py``) on every surface: the hosted connector,
the local server and the CLI. Used by ``keel_components_search`` (ranking, the ranked ``keyword``, the sections a
search leads with) and ``keel_help`` (a miss answers with the sections that match).

Quick start:
    >>> from keel.search import rank
    >>> [h.id for h in rank("rolling mean")][:1]
    ['RollingMean']
"""

from .score import Hit, Index, load_index, rank, split_name, words


__all__ = ["Hit", "Index", "load_index", "rank", "split_name", "words"]
