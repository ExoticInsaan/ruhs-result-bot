# RUHS Result Bot
Automatically fetches RUHS B.Sc Nursing results for the batch listed in `students.csv`.

- `students.csv` - name, roll no., enrolment no., year
- `ruhs_auto_result.py` - fills the RUHS result form for each student and saves result PDFs to `results/`

Run: `pip install playwright && playwright install chromium && python ruhs_auto_result.py`

Set `RESULT_URL` in the script to the RUHS result page link first.
