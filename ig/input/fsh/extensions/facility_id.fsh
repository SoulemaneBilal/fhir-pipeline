Extension: LocalFacilityIdentifier
Id: local-facility-identifier
Title: "Identifiant local de formation sanitaire"
Description: "Identifiant interne de la formation sanitaire propre au système d'information source."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/local-facility-identifier"
* ^status = #active
* ^context[+].type = #element
* ^context[=].expression = "Location"
* ^context[+].type = #element
* ^context[=].expression = "Organization"
* value[x] only string or Identifier
