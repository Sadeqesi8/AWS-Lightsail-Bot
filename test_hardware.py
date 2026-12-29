import unittest
from bot import hardware_lines,card

class Hardware(unittest.TestCase):
    def test_details(self):
        x={'state':{'name':'running'},'hardware':{'cpuCount':2,'ramSizeInGb':0.5,'disks':[{'isSystemDisk':True,'sizeInGb':40},{'isSystemDisk':False,'sizeInGb':20},{'sizeInGb':30,'isAttached':False}]}}
        self.assertIn("CPU: 2 vCPU\nRAM: 0.5 GB\nSystem Disk: 40 GB\nExtra Storage: 20 GB",card("demo",x))
    def test_missing(self):
        self.assertEqual(hardware_lines({}),['CPU: —','RAM: —','Storage: —'])
    def test_untyped(self):
        self.assertEqual(hardware_lines({'hardware':{'disks':[{'sizeInGb':40}]}})[-1],'Storage: 40 GB')
