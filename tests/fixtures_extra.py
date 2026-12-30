import pandas as pd, numpy as np
cols = pd.to_datetime(["2025-12-31","2024-12-31","2023-12-31","2022-12-31"])
f = lambda d: pd.DataFrame(d, index=cols).T
E = pd.DataFrame()
def get(t):
    if t == "SPY": return E, E, E
    if t == "BANK":
        return (f({"Total Revenue":[180e9,170e9,150e9,128e9],"Net Income":[58e9,54e9,49e9,37e9]}),
                f({"Total Assets":[4.0e12,3.9e12,3.8e12,3.7e12],"Receivables":[100e9,95e9,90e9,85e9],
                   "Stockholders Equity":[345e9,330e9,320e9,300e9]}),
                f({"Operating Cash Flow":[-42e9,-20e9,13e9,107e9],"Depreciation And Amortization":[8e9,7.5e9,7e9,6e9],"Change In Working Capital":[-90e9,-70e9,-30e9,60e9],
                   "Cash Dividends Paid":[-16e9,-14e9,-13e9,-12e9]}))
    return (f({"Total Revenue":[5e9,4.4e9,4.5e9,1.7e9],"Net Income":[-3.8e9,-4.7e9,-5.4e9,-6.8e9],"Gross Profit":[-0.1e9,-1.2e9,-2.0e9,-3.1e9]}),
            f({"Total Assets":[15e9,15.4e9,16.8e9,17.9e9],"Accounts Receivable":[0.5e9,0.3e9,0.2e9,0.1e9],"Inventory":[2.3e9,2.5e9,2.6e9,2.1e9],"Net PPE":[3.9e9,3.9e9,3.6e9,3.3e9]}),
            f({"Operating Cash Flow":[-1.0e9,-1.7e9,-4.7e9,-5.1e9],"Depreciation And Amortization":[1.1e9,1.0e9,1.1e9,0.9e9],"Capital Expenditure":[-1.6e9,-1.1e9,-1.0e9,-1.9e9],"Change In Working Capital":[0.2e9,0.3e9,-0.4e9,-0.6e9],"Stock Based Compensation":[0.6e9,0.9e9,1.0e9,1.6e9]}))
