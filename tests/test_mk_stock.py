import sys,io,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from mk_stock import parse_stock
from openpyxl import Workbook

def sample(n,qty='>12'):
    wb=Workbook()
    ws=wb.active
    ws.append(['Номенклатура','Название','Всего','Всего складов','Казань','FBS Казань'])
    for i in range(n):
        ws.append([i+1000,'Test',qty,2,'>10',2])
    ws.append(['Итого','Итого',120])
    s=io.BytesIO()
    wb.save(s)
    return s.getvalue()

class TestStock(unittest.TestCase):
    def test_limit(self):
        self.assertEqual(parse_stock(sample(10))['items']['1000']['wh'],{'Казань':'>10','FBS Казань':2})
    def test_filtered(self):
        with self.assertRaises(ValueError):parse_stock(sample(1))
    def test_wrong_total(self):
        with self.assertRaises(ValueError):parse_stock(sample(10,11))
