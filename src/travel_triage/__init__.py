"""Travel Triage clinician app (Part B).

Pure-Python building blocks, with no Streamlit import, so they can be tested
and reused (e.g. by a future API):

* ``reference``  disease table + endemic areas + rule settings (config/)
* ``patient``    the patient record entered by the clinician
* ``alerts``     outbreak alerts read from the collector's database
* ``places``     local gazetteer to place the patient's route on the map
* ``rules``      the explainable, rule-based risk engine
* ``followup``   questions the clinician may have missed
* ``mapview``    the Folium map
* ``i18n``       user-facing text, one JSON file per language
"""
