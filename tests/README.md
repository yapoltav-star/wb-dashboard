# Проверки

`python3 -m unittest discover -s tests -p 'test_*.py'`

`test_boost_monitor.py` проверяет перезапуск, повтор ошибок, неизменность
успешного дня, сбои чтения/записи, границы дат МСК, неполную выдачу,
несопоставимые полки, точные места и конфигурацию из отчёта Boost.
Остальные тесты проверяют каталог, воронку и рабочее место рейтингов.

test_ad_zones.py проверяет кампании, период и повторное чтение снимка без обращения к WB.

test_ad_keywords.py — точный фильтр кластера, агрегация и формат WB.

Поставки — python3 -m unittest discover -s tests -p test_supply_inbound.py и node tests/supply_matrix.cjs из корня.

test_mk_stock.py — проверка Excel mKeeper, нижних границ, фильтра и итогов.

node tests/rating_scenario.cjs — рейтинги и расчёт продаж по склейкам. test_rating_groups.py — составы и названия по частоте моделей.
