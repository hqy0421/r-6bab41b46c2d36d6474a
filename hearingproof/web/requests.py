"""Local workbench read routes and compatible form query decoding."""

from urllib.parse import parse_qs

from ..audio import playlists, preview
from ..edition import catalog, drafts
from ..review import assignments, audit, coverage, terminology, throughput
from ..storage import agenda, notebook
from ..storage.ledger import RuleError


def query_values(query):
    try:
        params = parse_qs(query, keep_blank_values=True, max_num_fields=24)
    except ValueError as error:
        raise RuleError("Too many query options") from error
    if any(len(values) != 1 for values in params.values()):
        raise RuleError("Each query option must have a single value")
    return {key: values[0] for key, values in params.items() if values[0] != ""}


def audio_view(parts, recording, query):
    options = query_values(query)
    if parts[1] == "waveform":
        return preview.inspect_window(recording, options)
    if parts[1] == "levels":
        return preview.channel_levels(recording, options)
    raise RuleError("Unknown listening view", 404)


def editorial_view(parts, state, recording, query):
    options = query_values(query)
    if parts == ["tools", "search"]:
        return audit.search(state, recording, options)
    if len(parts) == 3 and parts[:2] == ["tools", "trail"]:
        return audit.audit_trail(state, parts[2])
    if parts == ["tools", "activity"]:
        return throughput.activity(state, recording, options)
    if parts == ["tools", "coverage"]:
        return coverage.coverage(recording, state, options)
    if parts == ["tools", "notebook"]:
        return {"entries": notebook.list_entries(state, options), "kinds": notebook.KINDS}
    if parts == ["tools", "agenda"]:
        return agenda.check_agenda(state, recording)
    if parts == ["tools", "assignments"]:
        return assignments.dashboard(state, options)
    if parts == ["tools", "glossary"]:
        return terminology.wording_report(state)
    if parts == ["tools", "playlists"]:
        return {"playlists": playlists.list_playlists(state)}
    if parts == ["tools", "edition-drafts"]:
        return {"drafts": drafts.drafts(state)}
    if parts == ["tools", "quotes"]:
        return {"quotes": catalog.quotes(state)}
    if parts == ["tools", "editions"]:
        return {"editions": [catalog.edition_stats(row) for row in state["editions"].values()]}
    if parts == ["tools", "edition-comparison"]:
        return catalog.compare_editions(state, options.get("previous"), options.get("current"))
    raise RuleError("Unknown editorial view", 404)
