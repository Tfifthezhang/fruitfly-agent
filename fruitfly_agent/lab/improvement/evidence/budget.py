"""Reserve cumulative supply for synthesis across all extraction units."""


def extraction_limits(settings, budget):
    available = 100 - settings.supply.synthesis_reserve_percent
    return {key: max(0, maximum * available // 100 - budget[key])
            for key, maximum in (("characters", settings.supply.max_characters),
                                 ("responses", settings.supply.max_pages))}
