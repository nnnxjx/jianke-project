# -*- coding: utf-8 -*-
import os
import sys

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

from common.utils.driver import edge_detection
from pdd_sale.base_flow import BasePDDSaleFlow


class PDD_Sale(BasePDDSaleFlow):
    def _create_browser(self):
        return edge_detection("pdd-edge")


if __name__ == "__main__":
    pdd_automation = PDD_Sale()
    pdd_automation.start()
