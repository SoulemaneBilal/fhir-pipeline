// =============================================================================
// CodeSystems - Guide d'Implémentation FHIR Togo
// =============================================================================

CodeSystem: TogoFacilityCategoryCS
Id: facility-category
Title: "Catégories d'Établissements de Santé du Togo"
Description: "Pyramide sanitaire togolaise à 4 niveaux de soins (CHU, CHR, Hospital, CMS, USP)."
* ^url = "http://interop-sante.gouv.tg/fhir/cs/facility-category"
* ^status = #active
* ^experimental = false
* ^caseSensitive = true
* #CHU "Centre Hospitalier Universitaire (Niveau 4)" "Établissement national de soins tertiaires, d'enseignement et de recherche médicale"
* #CHR "Centre Hospitalier Régional (Niveau 3)" "Établissement de référence régionale pour les soins secondaires spécialisés"
* #Hospital "Centre Hospitalier Préfectoral / Hôpital de District (Niveau 2)" "Établissement hospitalier préfectoral ou de district assurant la chirurgie de premier recours"
* #CMS "Centre Médico-Social (Niveau 1)" "Formation sanitaire de premier niveau avec plateau technique allégé"
* #USP "Unité de Soins Périphériques (Niveau 1)" "Formation sanitaire périphérique de premier contact communautaire et de soins primaires"

CodeSystem: TogoHealthRegionCS
Id: health-region
Title: "Régions Sanitaires du Togo"
Description: "Nomenclature officielle des 6 régions sanitaires de la République Togolaise (ADR D-08)."
* ^url = "http://interop-sante.gouv.tg/fhir/cs/health-region"
* ^status = #active
* ^experimental = false
* ^caseSensitive = true
* #TG-SAV "Région sanitaire Savanes" "Région sanitaire septentrionale (chef-lieu Dapaong)"
* #TG-KAR "Région sanitaire Kara" "Région sanitaire du Nord (chef-lieu Kara)"
* #TG-CEN "Région sanitaire Centrale" "Région sanitaire du Centre (chef-lieu Sokodé)"
* #TG-PLA "Région sanitaire Plateaux" "Région sanitaire des Plateaux (chef-lieu Atakpamé)"
* #TG-MAR "Région sanitaire Maritime" "Région sanitaire Maritime (chef-lieu Tsévié)"
* #TG-LOM "Région sanitaire Grand Lomé" "Région sanitaire métropolitaine de la capitale Lomé"

CodeSystem: TogoHealthDistrictCS
Id: health-district
Title: "Districts Sanitaires du Togo"
Description: "Nomenclature officielle des 44 districts sanitaires de la République Togolaise (ADR D-08)."
* ^url = "http://interop-sante.gouv.tg/fhir/cs/health-district"
* ^status = #active
* ^experimental = false
* ^caseSensitive = true
* #TG-SAV-CIN "District sanitaire de Cinkassé (Savanes)"
* #TG-SAV-KPE "District sanitaire de Kpendjal (Savanes)"
* #TG-SAV-KPO "District sanitaire de Kpendjal-Ouest (Savanes)"
* #TG-SAV-OTI "District sanitaire de Oti (Savanes)"
* #TG-SAV-OTS "District sanitaire de Oti-Sud (Savanes)"
* #TG-SAV-TAN "District sanitaire de Tandjouaré (Savanes)"
* #TG-SAV-TON "District sanitaire de Tône (Savanes)"
* #TG-KAR-ASS "District sanitaire de Assoli (Kara)"
* #TG-KAR-BAS "District sanitaire de Bassar (Kara)"
* #TG-KAR-BIN "District sanitaire de Binah (Kara)"
* #TG-KAR-DAN "District sanitaire de Dankpen (Kara)"
* #TG-KAR-DOU "District sanitaire de Doufelgou (Kara)"
* #TG-KAR-KER "District sanitaire de Kéran (Kara)"
* #TG-KAR-KOZ "District sanitaire de Kozah (Kara)"
* #TG-CEN-BLI "District sanitaire de Blitta (Centrale)"
* #TG-CEN-MO "District sanitaire de Mô (Centrale)"
* #TG-CEN-SOT "District sanitaire de Sotouboua (Centrale)"
* #TG-CEN-TCH "District sanitaire de Tchamba (Centrale)"
* #TG-CEN-TCJ "District sanitaire de Tchaoudjo (Centrale)"
* #TG-PLA-AGU "District sanitaire de Agou (Plateaux)"
* #TG-PLA-AKE "District sanitaire de Akébou (Plateaux)"
* #TG-PLA-AMO "District sanitaire de Amou (Plateaux)"
* #TG-PLA-ANI "District sanitaire de Anié (Plateaux)"
* #TG-PLA-DAN "District sanitaire de Danyi (Plateaux)"
* #TG-PLA-EST "District sanitaire de Est-Mono (Plateaux)"
* #TG-PLA-HAH "District sanitaire de Haho (Plateaux)"
* #TG-PLA-KLO "District sanitaire de Kloto (Plateaux)"
* #TG-PLA-KPE "District sanitaire de Kpélé (Plateaux)"
* #TG-PLA-MOY "District sanitaire de Moyen-Mono (Plateaux)"
* #TG-PLA-OGU "District sanitaire de Ogou (Plateaux)"
* #TG-PLA-WAW "District sanitaire de Wawa (Plateaux)"
* #TG-MAR-AVE "District sanitaire de Avé (Maritime)"
* #TG-MAR-BAS "District sanitaire de Bas-Mono (Maritime)"
* #TG-MAR-LAC "District sanitaire de Lacs (Maritime)"
* #TG-MAR-VO "District sanitaire de Vo (Maritime)"
* #TG-MAR-YOT "District sanitaire de Yoto (Maritime)"
* #TG-MAR-ZIO "District sanitaire de Zio (Maritime)"
* #TG-LOM-AGO "District sanitaire de Agoè-Nyivé (Grand Lomé)"
* #TG-LOM-DS1 "District sanitaire de District Sanitaire N°1 (Grand Lomé)"
* #TG-LOM-DS2 "District sanitaire de District Sanitaire N°2 (Grand Lomé)"
* #TG-LOM-DS3 "District sanitaire de District Sanitaire N°3 (Grand Lomé)"
* #TG-LOM-DS4 "District sanitaire de District Sanitaire N°4 (Grand Lomé)"
* #TG-LOM-DS5 "District sanitaire de District Sanitaire N°5 (Grand Lomé)"
* #TG-LOM-GOL "District sanitaire de Golfe (Grand Lomé)"

CodeSystem: TogoPriorityPathologyCS
Id: priority-pathology
Title: "Pathologies Prioritaires du Togo"
Description: "Catalogue officiel des 9 groupes de pathologies prioritaires pour la santé publique au Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/cs/priority-pathology"
* ^status = #active
* ^experimental = false
* ^caseSensitive = true
* #MALARIA "Paludisme" "Endémie palustre à Plasmodium falciparum sous ses formes simples et graves"
* #ARI "Infections Respiratoires Aiguës" "Infections des voies respiratoires supérieures et pneumopathies aiguës"
* #DIARRHEA "Maladies diarrhéiques" "Gastro-entérites infectieuses, diarrhées aiguës avec déshydratation"
* #HIV "Infection par le VIH / SIDA" "Infection par le virus de l'immunodéficience humaine et comorbidités associées"
* #TB "Tuberculose" "Tuberculose pulmonaire et extra-pulmonaire, sensible ou résistante"
* #HTA "Hypertension Artérielle" "Maladie cardiovasculaire chronique et complications hypertensives"
* #DIABETES "Diabète" "Diabètes de type 1 et 2 et troubles métaboliques glycémiques"
* #SMI "Santé Maternelle et Infantile" "Obstétrique, accouchement, césarienne d'urgence, consultations prénatales"
* #MALNUTRITION "Malnutrition" "Malnutrition aiguë sévère (MAS) et modérée (MAM), carences en micronutriments"

CodeSystem: TogoPEVVaccinesCS
Id: pev-vaccines
Title: "Vaccins du Calendrier PEV Togo"
Description: "Nomenclature des antigènes et vaccins du Programme Élargi de Vaccination officiel du Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/cs/pev-vaccines"
* ^status = #active
* ^experimental = false
* ^caseSensitive = true
* #BCG "Vaccin BCG (Tuberculose)" "Bacille Calmette-Guérin pour la prévention de la tuberculose du nouveau-né"
* #VPO "Vaccin Poliomyélite Oral (VPO)" "Vaccin antipoliomyélitique oral bivalent"
* #VPI "Vaccin Poliomyélite Injectable (VPI)" "Vaccin antipoliomyélitique inactivé injectable"
* #PENTA "Vaccin Pentavalent (DTC-HepB-Hib)" "Vaccin combiné diphtérie, tétanos, coqueluche, hépatite B et Hib"
* #PCV13 "Vaccin Pneumococcique Conjugué (PCV13)" "Vaccin conjugué 13-valent contre le pneumocoque"
* #ROTA "Vaccin Rotavirus (Diarrhée à Rotavirus)" "Vaccin oral atténué contre les diarrhées sévères à rotavirus"
* #RR "Vaccin Rougeole-Rubéole (RR)" "Vaccin combiné atténué contre la rougeole et la rubéole"
* #VAA "Vaccin Anti-Amaril / Fièvre Jaune (VAA)" "Vaccin vivant atténué contre la fièvre jaune"
* #MEN-A "Vaccin Méningite A (Men-A)" "Vaccin méningococcique conjugué A"
* #VPH "Vaccin Papillomavirus Humain (VPH)" "Vaccin recombinant contre les papillomavirus oncogènes"
* #COVID19 "Vaccin COVID-19" "Vaccins autorisés contre l'infection à SARS-CoV-2 au Togo"

CodeSystem: TogoAgePrecisionCS
Id: age-precision
Title: "Précision de l'Âge Estimé"
Description: "Qualification du niveau de précision des dates de naissance en contexte d'état civil incomplet."
* ^url = "http://interop-sante.gouv.tg/fhir/cs/age-precision"
* ^status = #active
* ^experimental = false
* ^caseSensitive = true
* #EXACT "Date de naissance exacte" "Date de naissance connue au jour près attestée par acte d'état civil ou carnet"
* #YEAR_ONLY "Année de naissance uniquement (jour et mois estimés)" "Seule l'année de naissance est connue; le 1er janvier est conventionnellement renseigné"
* #ESTIMATED "Date entièrement estimée" "Date et âge estimés cliniquement lors de la consultation sans pièce d'identité"

CodeSystem: TogoConsentModeCS
Id: consent-mode
Title: "Modalités de Consentement Togo"
Description: "Niveaux de recueil du consentement du patient pour le partage et l'interopérabilité des données."
* ^url = "http://interop-sante.gouv.tg/fhir/cs/consent-mode"
* ^status = #active
* ^experimental = false
* ^caseSensitive = true
* #OPT_IN "Consentement exprès donné par le patient" "Accord formel et explicite du patient pour l'échange de ses données de santé"
* #OPT_OUT "Non-opposition du patient au partage des données" "Absence d'opposition expresse après information préalable du patient"
* #EMERGENCY "Consentement d'urgence présumé (soins vitaux)" "Prise en charge vitale en situation d'urgence où le recueil est impossible"

CodeSystem: TogoLocalClinicalTermsCS
Id: local-clinical-terms
Title: "Termes Cliniques Locaux du Togo"
Description: "Nomenclature des libellés et diagnostics cliniques locaux usuels en français au Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/cs/local-clinical-terms"
* ^status = #active
* ^experimental = false
* ^caseSensitive = true
* #TG-DIAG-B509 "Paludisme à Plasmodium falciparum sans complication"
* #TG-DIAG-B500 "Paludisme grave avec complications cérébrales"
* #TG-DIAG-B54 "Paludisme sans précision"
* #TG-DIAG-J069 "Infection aiguë des voies respiratoires supérieures"
* #TG-DIAG-J189 "Pneumopathie aiguë sans précision"
* #TG-DIAG-J209 "Bronchite aiguë sans précision"
* #TG-DIAG-A090 "Gastro-entérite d'origine infectieuse"
* #TG-DIAG-E86 "Déshydratation aiguë"
* #TG-DIAG-B20 "Maladie par le VIH avec maladies infectieuses et parasitaires"
* #TG-DIAG-B24 "Infection par le virus de l'immunodéficience humaine (VIH)"
* #TG-DIAG-A150 "Tuberculose pulmonaire confirmée par microscopie"
* #TG-DIAG-A162 "Tuberculose pulmonaire sans confirmation bactériologique"
* #TG-DIAG-I10 "Hypertension artérielle essentielle"
* #TG-DIAG-E109 "Diabète de type 1 sans complication"
* #TG-DIAG-E119 "Diabète de type 2 sans complication"
* #TG-DIAG-O80 "Accouchement unique spontané"
* #TG-DIAG-O82 "Accouchement unique par césarienne"
* #TG-DIAG-Z340 "Surveillance de première grossesse normale (CPN)"
* #TG-DIAG-E43 "Malnutrition protéino-énergétique sévère (MAS)"
* #TG-DIAG-E440 "Malnutrition protéino-énergétique modérée (MAM)"
