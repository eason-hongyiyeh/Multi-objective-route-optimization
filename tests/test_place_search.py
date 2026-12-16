"""單點推薦的離線邊界測試。"""
import json
import unittest
from unittest.mock import Mock

from place_search import search
from route_planner import QueryError


class PlaceSearchTests(unittest.TestCase):
    def setUp(self):
        self.planner = Mock()
        self.planner.query.return_value = dict(status='ok', destination={'id':'BL12'},
            arrival_at='2026-12-15T14:00:00', total_s=0, fare={'total_twd':0})
        self.q = dict(origin='BL12', departure_at='2026-12-15T14:00', holiday='0',
                      back='不用返回', kind='不限', stay='30', exit_min='5',
                      budget_min='60', walk='1200')

    def query(self, **values):
        def store(key, meters, hours):
            return dict(id=key, properties=dict(name=key, opening_hours=hours,
                        MapAccess=dict(meters=meters, codes=['BL12'], target=[121,25])))
        rows = [store('edge',1200,'24/7'), store('past',1201,'24/7'),
                store('unknown',120,''),store('closed',100,'08:00-14:10')]
        resources = {'/data/convenience_stores.geojson':json.dumps(dict(features=rows))}
        return search(self.planner, resources, {**self.q, **values})['items']

    def test_toilet_access(self):
        rows = [dict(id=s, properties=dict(name=s, opening_hours='24/7', Toilet={'status':s},
                     MapAccess=dict(meters=100, codes=['BL12'], target=[121,25])))
                for s in ['有','無','未確認','限顧客','來源衝突','候選（開放待確認）']]
        resources = {'/data/fuel_stations.geojson':json.dumps(dict(features=rows))}
        items = search(self.planner, resources, {**self.q, 'kind':'找廁所'})['items']
        self.assertEqual([(x['id'], x['pending']) for x in items],
                         [('有',False)])

    def test_local_hours_and_limit(self):
        self.assertEqual([(x['id'],x['pending']) for x in self.query()],
                         [('edge',False),('unknown',True)])
        self.assertEqual(self.planner.query.call_args.args[:2], ('BL12','BL12'))

    def test_budget_and_keyword(self):
        self.assertFalse(self.query(budget_min='30'))
        self.assertFalse(self.query(keyword='absent'))
        self.assertFalse(self.query(walk='99'))
        self.planner.query.return_value['fare']['total_twd']=25
        self.assertFalse(self.query(cost='24'))

    def test_incomplete_request(self):
        for options in [dict(back='待確認'),dict(back='需要返回'),dict(walk='1201'),dict(kind='寄放行李')]:
            with self.assertRaises(QueryError):
                self.query(**options)


    def test_preference_weight(self):
        from place_search import preference_score
        close = ('住宿', '景點', 120, 1200)
        favorite = ('景點', '景點', 720, 1200)
        self.assertGreater(preference_score(*close, 20), preference_score(*favorite, 20))
        self.assertLess(preference_score(*close, 80), preference_score(*favorite, 80))
        edge, unknown = self.query(preferred='便利商店', weight='65')
        self.assertEqual(edge['score'],65)
        self.assertIsNone(unknown['score'])
        self.assertIsNone(self.query()[0]['score'])
        with self.assertRaises(QueryError):
            self.query(preferred='便利商店', weight='101')

