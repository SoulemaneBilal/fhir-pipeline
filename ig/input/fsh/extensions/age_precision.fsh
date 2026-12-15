Extension: EstimatedAgePrecision
Id: estimated-age-precision
Title: "Précision de l'âge estimé"
Description: "Qualification du niveau de précision des dates de naissance (EXACT, YEAR_ONLY, ESTIMATED) en contexte d'état civil incomplet."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/estimated-age-precision"
* ^status = #active
* ^context[+].type = #element
* ^context[=].expression = "Patient.birthDate"
* ^context[+].type = #element
* ^context[=].expression = "Patient"
* value[x] only CodeableConcept or Coding or code
* valueCodeableConcept from TogoAgePrecisionVS (extensible)
* valueCoding from TogoAgePrecisionVS (extensible)
* valueCode from TogoAgePrecisionVS (extensible)
