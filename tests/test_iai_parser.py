import json
import os
import unittest
from unittest.mock import patch

import iai_parser


@patch.dict(os.environ, {}, clear=True)
class ParserTests(unittest.TestCase):
    stops = [{'name':'板橋','id':'BL07'}]

    @patch('iai_parser.http.client.HTTPSConnection')
    def test_disabled(self, connection):
        self.assertFalse(iai_parser.enabled())
        with self.assertRaises(ValueError):
            iai_parser.parse('板橋', self.stops)
        connection.assert_not_called()

    @patch('iai_parser.http.client.HTTPSConnection')
    def test_mock_response(self, connection):
        os.environ.update(NKUST_IAI_ENABLED='1', NKUST_IAI_KEY='offline-test')
        response = connection.return_value.getresponse.return_value
        response.status = 200
        fields = dict(origin='板橋', preferred='住宿', budget=90, clock='14:00')
        response.read.return_value = json.dumps({'choices':[{'message':{'content':json.dumps(fields)}}]})
        self.assertEqual(iai_parser.parse('從板橋出發',self.stops), dict(fields,kind='不限'))
        connection.return_value.request.assert_called_once()
        response.status = 401
        with self.assertRaises(ValueError):
            iai_parser.parse('板橋',self.stops)

    def test_invalid_responses(self):
        for fields in [{}, {'origin':'查無此站'}, {'clock':'25:00'}, {'walk':1201},
                       {'kind':'捏造類別'}, {'stay':True}, {'fare':0}, {'weight':101}]:
            with self.assertRaises(ValueError):
                iai_parser.validate(fields,self.stops)

