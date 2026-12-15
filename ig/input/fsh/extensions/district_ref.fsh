Extension: HealthDistrictReference
Id: health-district-reference
Title: "Référence au district sanitaire"
Description: "Rattachement explicite d'une formation sanitaire ou du domicile d'un patient à l'un des 44 districts sanitaires du Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/health-district-reference"
* ^status = #active
* ^context[+].type = #element
* ^context[=].expression = "Location"
* ^context[+].type = #element
* ^context[=].expression = "Patient.address"
* ^context[+].type = #element
* ^context[=].expression = "Address"
* value[x] only Coding or Reference(Location)
* valueCoding from TogoHealthDistrictVS (required)
