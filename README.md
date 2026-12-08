# Options Margin Trading Dashboard

Streamlit dealer view for naked short puts. Formulas match `Dealer_Liquidation_Simulator_simpleVersion.xlsx` and the AT/DT Options CR thresholds (**Notify 135% / Remind 120% / Liquidation 105%**).

## Deploy on Streamlit Community Cloud

1. Open [share.streamlit.io](https://share.streamlit.io)
2. Sign in with GitHub
3. **New app** → select this repo → main file `app.py`
4. Click **Deploy**

Public URL will look like: `https://<app-name>.streamlit.app`

## Local run

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Files

- `app.py` — dashboard
- `requirements.txt` — dependencies
