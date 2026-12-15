# Guide d'Implémentation FHIR Togo (TG-FHIR-IG)

## 1. Contexte National et Objectifs Stratégiques

Le **Guide d'Implémentation FHIR Togo** (`togo.fhir.ig`, version `1.0.0`) formalise le socle national d'interopérabilité sémantique et technique pour le système d'information sanitaire de la République Togolaise, sous l'autorité du **Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)**.

Dans le cadre de la feuille de route stratégique Togo Digital Santé 2025-2030, l'adoption du standard HL7 FHIR Release 4 (4.0.1) vise à :
1. **Fédérer les données cliniques et administratives** entre les différentes formations sanitaires (FOSA) du secteur public, confessionnel et privé.
2. **Standardiser les échanges d'information de santé** à travers l'ensemble des 6 régions sanitaires et 44 districts sanitaires du Togo.
3. **Harmoniser le codage clinique et terminologique** en s'appuyant sur les nomenclatures internationales (CIM-10, SNOMED CT, LOINC, ATC, UCUM) tout en préservant le contexte sanitaire et épidémiologique togolais.
4. **Alimenter de manière fiable le modèle de données de recherche OMOP CDM 5.4** pour la surveillance épidémiologique nationale et les études de santé publique.

---

## 2. Autorité Canonique et Espaces de Noms

L'ensemble des définitions formelles du guide est publié sous l'autorité canonique :
`http://interop-sante.gouv.tg/fhir`

### Espaces d'Identifiants Nationaux (NamingSystems / SIDs)
- **Identifiant Unique Patient (MPI)** : `http://interop-sante.gouv.tg/fhir/sid/patient-mpi` (IUP déterministe / réconciliation Splink)
- **Numéro National d'Identification (NNI)** : `http://interop-sante.gouv.tg/fhir/sid/nni` (Carte d'identité nationale / biométrie)
- **Identifiant Patient Local (IPP)** : `http://interop-sante.gouv.tg/fhir/sid/patient-local` (Dossier médical d'établissement)
- **Identifiant Formation Sanitaire (FOSA)** : `http://interop-sante.gouv.tg/fhir/sid/facility` (Code national unique FOSA)
- **Code District Sanitaire** : `http://interop-sante.gouv.tg/fhir/sid/district` (44 districts officiels, ADR D-08)
- **Code Région Sanitaire** : `http://interop-sante.gouv.tg/fhir/sid/region` (6 régions officielles, ADR D-08)
- **Identifiant Séjour / Consultation** : `http://interop-sante.gouv.tg/fhir/sid/encounter`
- **Identifiant Professionnel de Santé** : `http://interop-sante.gouv.tg/fhir/sid/practitioner`

---

## 3. Pyramide Sanitaire et Organisation Territoriale

Le système de santé du Togo repose sur une pyramide des soins organisée en 4 niveaux opérationnels :
- **Niveau 4 (Soins tertiaires)** : Centres Hospitaliers Universitaires (**CHU** - Sylvanus Olympio, Campus, Kara).
- **Niveau 3 (Soins secondaires régionaux)** : Centres Hospitaliers Régionaux (**CHR** - Dapaong, Kara Tomdè, Sokodé, Atakpamé, Tsévié, Lomé Commune).
- **Niveau 2 (Soins de premier recours chirurgical)** : Centres Hospitaliers Préfectoraux (**CHP**) et Hôpitaux de District (**Hospital**).
- **Niveau 1 (Soins primaires de proximité)** : Centres Médico-Sociaux (**CMS**) et Unités de Soins Périphériques (**USP**).

Le découpage sanitaire officiel (ADR D-08) comprend **6 régions sanitaires** (Savanes, Kara, Centrale, Plateaux, Maritime, Grand Lomé) subdivisées en **44 districts sanitaires**, garantissant un maillage territorial exhaustif sans aucun district orphelin.

---

## 4. Profils FHIR Nationaux Clés

Le guide spécifie 9 profils directeurs contraints pour répondre aux réalités de terrain togolaises :

| Profil | Ressource de Base | Périmètre Fonctionnel |
|---|---|---|
| **TogoPatient** | `Patient` | Identité patient multi-identifiants (MPI, IPP local, NNI), état civil, précision d'âge estimé et adresse géographique |
| **TogoEncounter** | `Encounter` | Consultation externe, hospitalisation ou urgence, ordonnancement chronologique et rattachement FOSA |
| **TogoCondition** | `Condition` | Diagnostics cliniques des 9 pathologies prioritaires en double codage CIM-10 et SNOMED CT |
| **TogoObservation** | `Observation` | Signes vitaux et examens biologiques LOINC avec obligation stricte d'unités normalisées UCUM |
| **TogoProcedure** | `Procedure` | Actes médico-chirurgicaux essentiels et chirurgies obstétricales d'urgence (césariennes, accouchements) |
| **TogoMedicationRequest** | `MedicationRequest` | Prescriptions thérapeutiques selon la nomenclature officielle ATC de l'OMS |
| **TogoImmunization** | `Immunization` | Vaccinations du calendrier officiel du Programme Élargi de Vaccination (PEV) du Togo |
| **TogoLocation** | `Location` | Établissements et formations sanitaires physiques géoréférencés (GPS) et classés selon la pyramide sanitaire |
| **TogoOrganization** | `Organization` | Entités administratives et hiérarchiques de santé (MSHP, DRS, Districts, Directions hospitalières) |

---

## 5. Extensions Contextuelles

Pour adresser les spécificités structurelles de la collecte de données au Togo, 4 extensions sont formalisées :
1. **`estimated-age-precision`** : Précision de la date de naissance (`EXACT`, `YEAR_ONLY`, `ESTIMATED`), adaptée aux zones rurales et aux patients sans acte de naissance complet.
2. **`local-facility-identifier`** : Traçabilité des identifiants historiques ou locaux attribués aux établissements de soins.
3. **`health-district-reference`** : Rattachement explicite d'un établissement ou de l'adresse d'un patient à l'un des 44 districts sanitaires nationaux.
4. **`consent-mode`** : Modalité de recueil du consentement du patient (`OPT_IN`, `OPT_OUT`, `EMERGENCY`) conformément à la loi togolaise sur la protection des données personnelles.

---

## 6. Vocabulaires et Terminologies en Français

L'ensemble des jeux de valeurs (`ValueSet`) et vocabulaires contrôlés (`CodeSystem`) est documenté en langue française avec la spécification locale `fr-TG` :
- `cs/facility-category` & `vs/facility-category` : Pyramide sanitaire à 5 catégories.
- `cs/health-region` & `vs/health-region` : Les 6 régions sanitaires.
- `cs/health-district` & `vs/health-district` : Les 44 districts sanitaires.
- `cs/priority-pathology` & `vs-togo-priority-conditions-fr` : 9 pathologies prioritaires nationales (Paludisme, IRA, Diarrhées, VIH, TB, HTA, Diabète, SMI, Malnutrition).
- `cs/pev-vaccines` & `vs-togo-pev-vaccines-fr` : Calendrier vaccinal officiel PEV du nourrisson et de la femme enceinte.
- `vs-togo-vital-signs-lab-fr` : Constantes vitales et biologie de routine LOINC.
- `vs-togo-essential-medications-fr` : Médicaments essentiels nationaux ATC.
- `vs-togo-procedures-fr` : Actes chirurgicaux et obstétricaux SNOMED CT.
- `cs/age-precision` & `vs/age-precision` : Niveaux de précision temporelle d'âge.

---

## 7. Gouvernance et Invariants Cliniques

Le guide applique des règles de cohérence clinique strictes, notamment :
- **Invariant INV-01** : Toute observation quantitative doit impérativement référencer le système UCUM (`http://unitsofmeasure.org`).
- **Invariant INV-02** : Les actes obstétricaux et maternités (césariennes, accouchements, CPN) sont strictement réservés aux patientes de sexe féminin (`Patient.gender = 'female'`).
