"""Transport source-owned whole-building measure proposals into their review.

This adapter grants no method approval. The receiving reviewer rechecks the
registered complete package, current original bytes and exact configuration.
Other already-supported thermal families retain their existing dispatch.
"""
SOURCE_KEY = 'source_measures_context'


def selected(configuration):
    evidence = getattr(configuration, 'solar_evidence', None)
    return (len(configuration.zones) == 2
        and configuration.zone_coupling == 'uncoupled_iso52016'
        and evidence is not None
        and evidence.method == 'cz264_annex5_c5_simplified')


def inspect(source_document, configuration, package, *, stage='whole_package'):
    if not selected(configuration):
        return None
    from . import penb_multizone_thermal_scope
    return penb_multizone_thermal_scope.variant_context_for(
        source_document, package, stage=stage)


def bind(compiled, configuration, source_document, package, *, stage='whole_package'):
    context = inspect(source_document, configuration, package, stage=stage)
    if context is None:
        return None
    previous = compiled.get(SOURCE_KEY)
    if previous is not None and previous != context:
        raise ValueError('The proposed variant already contains a different source context.')
    compiled[SOURCE_KEY] = context
    return context
