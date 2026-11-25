import pytest


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Middle East respiratory syndrome (MERS) – Qatar", {"mers"}),
        ("Circulating vaccine-derived poliovirus type 1 – Syrian Arab Republic", {"polio"}),
        ("Ebola Bundibugyo Virus Disease in Kenya", {"ebola"}),
        ("Rocky Mountain Spotted Fever in Mexico", {"rickettsia"}),
        ("Avian influenza A(H9N2) – Multi-country", {"h5n1"}),
        ("Multidrug-Resistant Typhoid Fever in Senegal", {"typhoid"}),
        ("Hepatitis E in Chad", {"hev"}),
        ("Hepatitis A in Costa Rica", {"hav"}),
        ("Crimean-Congo haemorrhagic fever – Iraq", {"cchf"}),
        ("Côte d’Ivoire: dengue", {"dengue"}),
        ("Rift Valley fever – Senegal", {"rvf"}),
        ("Plague - Democratic Republic of the Congo", {"plague"}),
        ("Nipah virus infection - India", {"nipah"}),
        ("Diphtheria - Nigeria", {"diphtheria"}),
        ("Melioidosis cases after flooding in Thailand", {"melioidosis"}),
        ("Brucellosis linked to raw milk cheese", {"brucellosis"}),
        ("Visceral leishmaniasis (kala-azar) - Kenya", {"vl"}),
        (
            "Rhodesiense sleeping sickness in a traveller returning from Zambia",
            {"hat_rhodesiense", "hat_gambiense"},
        ),
    ],
)
def test_title_matches(diseases, title, expected):
    assert {d.id for d in diseases.match(title)} == expected


def test_generic_malaria_maps_to_both_species(diseases):
    assert {d.id for d in diseases.match("Malaria in Panama")} == {"malaria_pf", "malaria_pv"}


def test_cutaneous_leishmaniasis_is_not_visceral(diseases):
    # Only the visceral form is in the table; a bare "leishmaniasis" is usually cutaneous.
    assert diseases.match("Cutaneous leishmaniasis in Syria") == []


def test_title_wins_over_body(diseases):
    found = diseases.match("Dengue in Peru", "Unlike malaria, dengue is transmitted by Aedes.")
    assert [d.id for d in found] == ["dengue"]


def test_body_used_when_title_has_no_disease(diseases):
    found = diseases.match("Weekly report", "Locally acquired chikungunya cases in France.")
    assert [d.id for d in found] == ["chikungunya"]


def test_whole_words_only(diseases):
    # "farmers" contains "mers"; "Lassana" contains "lassa"
    assert diseases.match("Farmers meeting in Lassana") == []


def test_acronyms_are_case_sensitive(diseases):
    assert [d.id for d in diseases.match("TBE cases in Austria")] == ["tbe"]
    assert diseases.match("tbe tbe") == []


def test_unknown_disease_returns_nothing(diseases):
    assert diseases.match("Shamonda virus in human - France") == []


def test_aliases_must_point_to_table_rows():
    from outbreak_collector.enrich.diseases import Disease, DiseaseMatcher

    with pytest.raises(ValueError):
        DiseaseMatcher({"dengue": Disease("dengue", "Dengue")}, {"not_a_disease": ["x"]})
