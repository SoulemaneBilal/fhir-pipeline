// =============================================================================
// ValueSets - Guide d'Implémentation FHIR Togo
// =============================================================================

// --- 1. Catégories de formations sanitaires ---
ValueSet: TogoFacilityCategoryVS
Id: facility-category
Title: "Catégories de Formations Sanitaires du Togo"
Description: "Jeux de valeurs des 5 catégories de la pyramide sanitaire togolaise (CHU, CHR, Hospital, CMS, USP)."
* ^url = "http://interop-sante.gouv.tg/fhir/vs/facility-category"
* ^status = #active
* ^experimental = false
* include codes from system $CS_FACILITY_CATEGORY

ValueSet: VSTogoFacilityCategoriesFR
Id: vs-togo-facility-categories-fr
Title: "Jeu de valeurs des catégories de la pyramide sanitaire du Togo (Français)"
Description: "Niveaux et types d'établissements de soins du Togo (CHU, CHR, CHP/Hôpital, CMS, USP)."
* ^url = "http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-facility-categories-fr"
* ^status = #active
* ^experimental = false
* include codes from system $CS_FACILITY_CATEGORY


// --- 2. Régions Sanitaires ---
ValueSet: TogoHealthRegionVS
Id: health-region
Title: "Régions Sanitaires du Togo"
Description: "Jeux de valeurs des 6 régions sanitaires officielles du Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/vs/health-region"
* ^status = #active
* ^experimental = false
* include codes from system $CS_HEALTH_REGION

ValueSet: VSTogoHealthRegionsFR
Id: vs-togo-health-regions-fr
Title: "Jeu de valeurs des 6 régions sanitaires du Togo (ADR D-08)"
Description: "Les 6 régions sanitaires officielles du Togo (Savanes, Kara, Centrale, Plateaux, Maritime, Grand Lomé)."
* ^url = "http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-health-regions-fr"
* ^status = #active
* ^experimental = false
* include codes from system $CS_HEALTH_REGION


// --- 3. Districts Sanitaires ---
ValueSet: TogoHealthDistrictVS
Id: health-district
Title: "Districts Sanitaires du Togo"
Description: "Jeux de valeurs des 44 districts sanitaires officiels du Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/vs/health-district"
* ^status = #active
* ^experimental = false
* include codes from system $CS_HEALTH_DISTRICT

ValueSet: VSTogoHealthDistrictsFR
Id: vs-togo-health-districts-fr
Title: "Jeu de valeurs des 44 districts sanitaires du Togo (ADR D-08)"
Description: "Les 44 districts sanitaires officiels du Togo rattachés aux 6 régions sanitaires."
* ^url = "http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-health-districts-fr"
* ^status = #active
* ^experimental = false
* include codes from system $CS_HEALTH_DISTRICT


// --- 4. Pathologies Prioritaires ---
ValueSet: TogoPriorityPathologyVS
Id: priority-pathology
Title: "Pathologies Prioritaires du Togo"
Description: "Jeux de valeurs des 9 groupes de pathologies prioritaires nationales."
* ^url = "http://interop-sante.gouv.tg/fhir/vs/priority-pathology"
* ^status = #active
* ^experimental = false
* include codes from system $CS_PRIORITY_PATHOLOGY

ValueSet: VSTogoPriorityConditionsFR
Id: vs-togo-priority-conditions-fr
Title: "Jeu de valeurs des 9 pathologies prioritaires du Togo (Français)"
Description: "Codes diagnostiques CIM-10, SNOMED CT et nationaux en français couvrant les 9 pathologies prioritaires du Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-priority-conditions-fr"
* ^status = #active
* ^experimental = false
* include codes from system $CS_PRIORITY_PATHOLOGY
* $ICD10#A09.0 "Gastro-entérite d'origine infectieuse"
* $ICD10#A15.0 "Tuberculose pulmonaire confirmée par microscopie"
* $ICD10#A16.2 "Tuberculose pulmonaire sans confirmation bactériologique"
* $ICD10#B20 "Maladie par le VIH avec maladies infectieuses et parasitaires"
* $ICD10#B24 "Infection par le virus de l'immunodéficience humaine (VIH)"
* $ICD10#B50.0 "Paludisme grave avec complications cérébrales"
* $ICD10#B50.9 "Paludisme à Plasmodium falciparum"
* $ICD10#B54 "Paludisme sans précision"
* $ICD10#E10.9 "Diabète de type 1 sans complication"
* $ICD10#E11.9 "Diabète de type 2 sans complication"
* $ICD10#E43 "Malnutrition protéino-énergétique sévère (MAS)"
* $ICD10#E44.0 "Malnutrition protéino-énergétique modérée (MAM)"
* $ICD10#E86 "Déshydratation aiguë"
* $ICD10#I10 "Hypertension artérielle essentielle"
* $ICD10#J06.9 "Infection aiguë des voies respiratoires supérieures"
* $ICD10#J18.9 "Pneumopathie aiguë sans précision"
* $ICD10#J20.9 "Bronchite aiguë sans précision"
* $ICD10#O80 "Accouchement unique spontané"
* $ICD10#O82 "Accouchement unique par césarienne"
* $ICD10#Z34.0 "Surveillance de première grossesse normale (CPN)"
* $SCT#154283005 "Tuberculose pulmonaire"
* $SCT#169446002 "Soins prénatals (CPN)"
* $SCT#195708003 "Infection respiratoire aiguë (IRA)"
* $SCT#233604007 "Pneumonie"
* $SCT#236070008 "Déshydratation"
* $SCT#236973005 "Accouchement normal"
* $SCT#238107002 "Malnutrition aiguë modérée"
* $SCT#238108007 "Malnutrition aiguë sévère"
* $SCT#240742007 "Infection à Plasmodium falciparum"
* $SCT#44054006 "Diabète de type 2"
* $SCT#46635009 "Diabète de type 1"
* $SCT#59621000 "Hypertension artérielle"
* $SCT#61462000 "Paludisme (Concept standard)"
* $SCT#62315008 "Diarrhée"
* $SCT#86406008 "Infection à VIH"


// --- 5. Vaccins du Calendrier PEV ---
ValueSet: TogoPEVVaccinesVS
Id: pev-vaccines
Title: "Vaccins du Programme Élargi de Vaccination"
Description: "Jeux de valeurs des antigènes du calendrier PEV Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/vs/pev-vaccines"
* ^status = #active
* ^experimental = false
* include codes from system $CS_PEV_VACCINES

ValueSet: VSTogoPEVVaccinesFR
Id: vs-togo-pev-vaccines-fr
Title: "Jeu de valeurs des vaccins du Programme Élargi de Vaccination du Togo (Français)"
Description: "Vaccins essentiels PEV Togo selon codes nationaux et codes ATC."
* ^url = "http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-pev-vaccines-fr"
* ^status = #active
* ^experimental = false
* include codes from system $CS_PEV_VACCINES
* $ATC#J07AN01 "Vaccin BCG (Tuberculose)"
* $ATC#J07BD53 "Vaccin Rougeole-Rubéole (RR)"
* $ATC#J07BF02 "Vaccin Poliomyélite Oral (VPO)"
* $ATC#J07BL01 "Vaccin Fièvre Jaune (VAA)"
* $ATC#J07CA09 "Vaccin Pentavalent (DTC-HepB-Hib)"


// --- 6. Précision de l'Âge Estimé ---
ValueSet: TogoAgePrecisionVS
Id: age-precision
Title: "Précision de l'Âge Estimé"
Description: "Jeux de valeurs des niveaux de précision de l'âge."
* ^url = "http://interop-sante.gouv.tg/fhir/vs/age-precision"
* ^status = #active
* ^experimental = false
* include codes from system $CS_AGE_PRECISION


// --- 7. Modalités de Consentement ---
ValueSet: TogoConsentModeVS
Id: consent-mode
Title: "Modalités de Consentement Togo"
Description: "Jeux de valeurs des modalités de recueil du consentement du patient."
* ^url = "http://interop-sante.gouv.tg/fhir/vs/consent-mode"
* ^status = #active
* ^experimental = false
* include codes from system $CS_CONSENT_MODE


// --- 8. Constantes Vitales et Biologie LOINC ---
ValueSet: VSTogoVitalSignsLabFR
Id: vs-togo-vital-signs-lab-fr
Title: "Jeu de valeurs des constantes vitales et examens biologiques LOINC (Français)"
Description: "Codes LOINC avec libellés officiels en français pour les signes vitaux et examens biologiques au Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-vital-signs-lab-fr"
* ^status = #active
* ^experimental = false
* $LOINC#11884-4 "Âge gestationnel"
* $LOINC#1558-6 "Glycémie à jeun sérum/plasma"
* $LOINC#2345-7 "Glycémie à jeun"
* $LOINC#24467-3 "Numération des lymphocytes CD4"
* $LOINC#25836-8 "Charge virale plasmatique VIH-1"
* $LOINC#29463-7 "Poids corporel"
* $LOINC#4548-4 "Hémoglobine glyquée (HbA1c)"
* $LOINC#56072-2 "Périmètre brachial (PB)"
* $LOINC#58900-2 "Test de Diagnostic Rapide (TDR) Paludisme"
* $LOINC#59408-5 "Saturation pulsée en oxygène (SpO2)"
* $LOINC#718-7 "Taux d'hémoglobine"
* $LOINC#75622-1 "Test rapide dépistage VIH 1 et 2"
* $LOINC#82810-3 "Statut de grossesse"
* $LOINC#8302-2 "Taille corporelle"
* $LOINC#8310-5 "Température corporelle"
* $LOINC#8462-4 "Pression artérielle diastolique (PAD)"
* $LOINC#8480-6 "Pression artérielle systolique (PAS)"
* $LOINC#8867-4 "Fréquence cardiaque"
* $LOINC#89270-3 "Percentile du périmètre brachial (MUAC)"
* $LOINC#89371-9 "GeneXpert MTB/RIF crachats"
* $LOINC#9279-1 "Fréquence respiratoire"


// --- 9. Médicaments Essentiels ATC ---
ValueSet: VSTogoEssentialMedicationsFR
Id: vs-togo-essential-medications-fr
Title: "Jeu de valeurs des médicaments essentiels du Togo ATC (Français)"
Description: "Codes ATC OMS en français pour les protocoles thérapeutiques nationaux du Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-essential-medications-fr"
* ^status = #active
* ^experimental = false
* $ATC#A07CA "Sels de réhydratation orale (SRO)"
* $ATC#A10BA02 "Metformine"
* $ATC#A10BB01 "Glibenclamide"
* $ATC#A11CA01 "Vitamine A (rétinol)"
* $ATC#A12CB01 "Sulfate de zinc pédiatrique"
* $ATC#B03AA07 "Sulfate ferreux + acide folique"
* $ATC#C08CA01 "Amlodipine"
* $ATC#C09AA02 "Énalapril"
* $ATC#C09CA01 "Losartan"
* $ATC#H01BB02 "Ocytocine (prévention hémorragie délivrance)"
* $ATC#J01CA04 "Amoxicilline"
* $ATC#J01DB04 "Céfazoline injectable (antibioprophylaxie obstétricale)"
* $ATC#J04AK02 "4FDC (RHZE) Antituberculeux combiné"
* $ATC#J04AM06 "RH (Rifampicine + Isoniazide)"
* $ATC#J05AJ03 "Dolutégravir (DTG)"
* $ATC#J05AR13 "TLD (Ténofovir + Lamivudine + Dolutégravir)"
* $ATC#P01BD51 "Sulfadoxine-pyriméthamine (TPI grossesse)"
* $ATC#P01BE03 "Artésunate injectable (paludisme grave)"
* $ATC#P01BF01 "Artéméther et luméfantrine (ACT)"
* $ATC#R03AC02 "Salbutamol aérosol"
* $ATC#V06DX "Aliment Thérapeutique Prêt à l'Emploi (ATPE / Plumpy'Nut)"


// --- 10. Actes et Chirurgies SNOMED CT ---
ValueSet: VSTogoProceduresFR
Id: vs-togo-procedures-fr
Title: "Jeu de valeurs des actes médico-chirurgicaux et obstétricaux du Togo (Français)"
Description: "Codes SNOMED CT d'actes chirurgicaux, obstétricaux et de soins essentiels au Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-procedures-fr"
* ^status = #active
* ^experimental = false
* $SCT#11466000 "Césarienne"
* $SCT#236973005 "Accouchement normal par voie basse"
* $SCT#169446002 "Consultation prénatale (CPN)"
* $SCT#28318000 "Épisiotomie"
* $SCT#80146002 "Appendicectomie"
* $SCT#52735008 "Cure de hernie / Herniorraphie"
* $SCT#44870007 "Circoncision"
* $SCT#182705007 "Perfusion intraveineuse"
* $SCT#5447007 "Transfusion de sang total ou concentré érythrocytaire"
* $SCT#225358003 "Soins de plaie et pansement"
* $SCT#225725000 "Réanimation néonatale"
* $SCT#399097000 "Administration de vaccin"
