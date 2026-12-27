import pandas as pd, numpy as np
cols = pd.to_datetime(["2025-08-31","2024-09-01","2023-09-03","2022-08-28","2021-08-29"])
def frame(rows): return pd.DataFrame(rows, index=cols).T
# yfinance layout: rows = line items, columns = period ends (newest first), CapEx negative
inc = frame({"Total Revenue":[275e9,254e9,242e9,227e9,np.nan],"Net Income":[8.1e9,7.4e9,6.3e9,5.8e9,np.nan],
             "Reconciled Depreciation":[2.4e9,2.2e9,2.1e9,1.9e9,np.nan],
             # for the Beneish / Altman / Piotroski scores and the dilution check
             "Gross Profit":[34.6e9,31.2e9,29.2e9,27.3e9,np.nan],
             "Selling General And Administration":[24.0e9,22.4e9,21.0e9,19.8e9,np.nan],
             "EBIT":[10.6e9,9.3e9,8.1e9,7.8e9,np.nan],
             "Diluted Average Shares":[444e6,445e6,446e6,447e6,np.nan]})
bal = frame({"Total Assets":[77e9,69e9,68e9,64e9,59e9],"Receivables":[3.2e9,2.7e9,2.3e9,2.2e9,1.8e9],
             "Inventory":[18.6e9,18.6e9,16.7e9,17.9e9,14.2e9],"Current Assets":[38e9,34e9,35e9,32e9,29e9],
             "Net PPE":[31e9,29e9,26.7e9,24.6e9,23.5e9],
             "Current Liabilities":[35e9,31e9,33e9,32e9,29e9],"Retained Earnings":[20e9,17e9,15e9,12e9,10e9],
             "Total Liabilities Net Minority Interest":[52e9,47e9,43e9,43e9,41e9],
             "Stockholders Equity":[25e9,22e9,25e9,21e9,18e9],"Long Term Debt":[5.8e9,5.8e9,6.5e9,6.6e9,6.7e9]})
cf  = frame({"Operating Cash Flow":[13.3e9,11.3e9,11.1e9,7.4e9,np.nan],"Depreciation And Amortization":[2.4e9,2.2e9,2.1e9,1.9e9,np.nan],
             "Capital Expenditure":[-5.5e9,-4.7e9,-4.3e9,-3.9e9,np.nan],"Change In Working Capital":[1.2e9,0.5e9,1.5e9,-1.9e9,np.nan],
             "Net Income From Continuing Operations":[8.1e9,7.4e9,6.3e9,5.8e9,np.nan],
             "Stock Based Compensation":[0.95e9,0.82e9,0.77e9,0.72e9,np.nan],
             # capital allocation (2024 includes the $15 special dividend)
             "Cash Dividends Paid":[-2.2e9,-8.6e9,-1.7e9,-1.5e9,np.nan],
             "Repurchase Of Capital Stock":[-0.9e9,-0.7e9,-0.68e9,-0.44e9,np.nan],
             "Net Issuance Payments Of Debt":[-0.1e9,-0.1e9,-0.8e9,-0.8e9,np.nan]})
# A deliberately ugly company: earnings ahead of cash, receivables ballooning, capex heavy
cols2 = cols[:4]
def f2(rows): return pd.DataFrame(rows, index=cols2).T
bad_inc = f2({"Total Revenue":[12e9,11e9,10e9,9e9],"Net Income":[1.5e9,1.3e9,1.1e9,0.9e9]})
bad_bal = f2({"Total Assets":[20e9,18e9,16e9,15e9],"Accounts Receivable":[5e9,3.6e9,2.8e9,2.4e9],"Inventory":[2e9,1.8e9,1.65e9,1.5e9]})
bad_cf  = f2({"Operating Cash Flow":[-0.2e9,0.3e9,0.5e9,0.6e9],"Depreciation And Amortization":[0.4e9,0.35e9,0.3e9,0.3e9],
              "Capital Expenditure":[-1.1e9,-0.9e9,-0.6e9,-0.4e9],"Change In Working Capital":[-1.9e9,-1.2e9,-0.8e9,-0.5e9],"Stock Based Compensation":[0.5e9,0.4e9,0.3e9,0.2e9]})
# No working-capital line → balance-sheet fallback
nowc_cf = bad_cf.drop(index="Change In Working Capital")
nowc_bal = bad_bal.copy(); 
for k,v in {"Current Assets":[9e9,7.5e9,6.5e9,6e9],"Cash And Cash Equivalents":[1e9,1.2e9,1.3e9,1.4e9],"Current Liabilities":[4e9,3.8e9,3.5e9,3.4e9],"Current Debt":[0.5e9,0.5e9,0.4e9,0.4e9]}.items():
    nowc_bal.loc[k]=v
