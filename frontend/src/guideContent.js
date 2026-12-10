export const GUIDE_META = {
  title: { nl: "Gebruikersgids", en: "User Guide" },
  subtitle: {
    nl: "Circulaire Bagger Consortium — stap voor stap",
    en: "Circulaire Bagger Consortium — step by step",
  },
  intro: {
    nl: "Deze gids laat zien hoe u een waterbodemonderzoek uploadt, ordent en de CBC-classificatieresultaten leest. De gids groeit mee: nieuwe functies worden hier toegevoegd zodra ze live gaan.",
    en: "This guide shows how to upload and organize a sediment report and read the CBC classification results. The guide grows over time: new features are added here as they ship.",
  },
};

// `body` is the full text on the guide page. `help`, when present, is the
// shorter version the info icon on that step's page shows instead.
export const STEPS = [
  {
    id: "login",
    number: 1,
    page: null,
    group: { nl: "Aan de slag", en: "Getting started" },
    title: { nl: "Inloggen", en: "Log in" },
    body: {
      nl: [
        "Log in met uw e-mailadres of gebruikersnaam en uw wachtwoord.",
        "Nog geen account? Zie stap 3, 'Account en organisatie'. Wachtwoord kwijt? Klik op 'Wachtwoord vergeten?'.",
      ],
      en: [
        "Log in with your email address or username and your password.",
        "No account yet? See step 3, 'Account and organisation'. Lost your password? Click 'Forgot your password?'.",
      ],
    },
    shots: [{ image: "/assets/guide/step-login.png", alt: { nl: "Inlogscherm", en: "Login screen" } }],
  },
  {
    id: "overview",
    number: 2,
    page: null,
    group: { nl: "Aan de slag", en: "Getting started" },
    title: { nl: "Overzicht", en: "Overview" },
    body: {
      nl: [
        "Vanuit de navigatie kunt u:",
        "• Nieuwe bestanden uploaden",
        "• De resultaten van de analyse bekijken",
        "• De geschiedenis van alle geüploade bestanden bekijken",
        "Op de pagina's Upload, Analyse en Bestanden opent het info-icoon rechtsboven een korte uitleg van die pagina.",
        "Via 'Account & organisatie' linksonder, onder uw naam, beheert u uw account en organisatie (zie stap 3).",
      ],
      en: [
        "From the navigation you can:",
        "• Upload new files",
        "• View the results of the analysis",
        "• View the history of all uploaded files",
        "On the Upload, Analysis and Files pages, the info icon at the top right opens a short explanation of that page.",
        "'Account & organisation' at the bottom left, below your name, manages your account and organisation (see step 3).",
      ],
    },
    shots: [{ image: "/assets/guide/step-overview.png", alt: { nl: "Navigatiemenu", en: "Navigation menu" } }],
  },
  {
    id: "account",
    number: 3,
    page: null,
    group: { nl: "Aan de slag", en: "Getting started" },
    title: { nl: "Account en organisatie", en: "Account and organisation" },
    body: {
      nl: [
        "Account aanmaken: klik op het inlogscherm op 'Account aanmaken'. Vul uw naam, e-mailadres, een wachtwoord en de naam van uw organisatie in, en ga akkoord met de gegevensverklaring.",
        "Werkt uw organisatie al met de tool? Vul dan precies dezelfde naam in; de beheerder voegt u bij de goedkeuring aan uw collega's toe. Anders wordt u eigenaar van een nieuwe organisatie.",
        "Een beheerder keurt elk nieuw account goed. U krijgt een e-mail zodra u kunt inloggen.",
        "Bij de eerste keer inloggen gaat u akkoord met de gegevensverklaring. Hebt u vragen over uw gegevens, of wilt u ze inzien, laten aanpassen of verwijderen? Mail dan naar demo@example.com.",
        "Via 'Account & organisatie' onder uw naam in het menu ziet u uw account en wie er in uw organisatie zitten. Daar zet u ook aan of uit of CBC contact met u mag opnemen.",
        "Collega's uitnodigen: klik bij 'Uitnodigen' op 'Uitnodigingslink maken', kopieer de link en stuur die naar uw collega. Elke link werkt één keer en verloopt na 7 dagen. Wie zich via de link aanmeldt, komt direct in uw organisatie en ziet na goedkeuring haar projecten. Stuur de link dus alleen naar mensen die u vertrouwt.",
        "Alleen de eigenaar van de organisatie kan de naam en het logo wijzigen en leden verwijderen. Uitnodigen kan ieder lid.",
      ],
      en: [
        "Create an account: on the sign-in screen, click 'Create an account'. Enter your name, email address, a password and your organisation's name, and accept the data agreement.",
        "Does your organisation already use the tool? Then enter exactly the same name; the admin adds you to your colleagues when approving. Otherwise you become the owner of a new organisation.",
        "An admin approves every new account. You get an email once you can sign in.",
        "The first time you sign in, you accept the data agreement. Questions about your data, or want to see, correct or delete it? Email demo@example.com.",
        "Under 'Account & organisation' below your name in the menu you see your account and who is in your organisation. That is also where you choose whether CBC may contact you.",
        "Invite colleagues: under 'Invite', click 'Create invite link', copy the link and send it to your colleague. Each link works once and expires after 7 days. Whoever signs up through the link joins your organisation straight away and, once approved, sees its projects. So only send it to people you trust.",
        "Only the organisation's owner can change its name and logo and remove members. Any member can invite.",
      ],
    },
    shots: [
      { image: "/assets/guide/step-register.png", alt: { nl: "Account aanmaken", en: "Create an account" } },
      { image: "/assets/guide/step-account.png", alt: { nl: "Account en organisatie", en: "Account and organisation" } },
    ],
  },
  {
    id: "organize",
    number: 4,
    page: "upload",
    group: { nl: "Bestanden uploaden", en: "Uploading files" },
    title: { nl: "Project kiezen", en: "Choose a project" },
    body: {
      nl: [
        "Kies bovenaan het project waartoe de rapporten horen, of maak er een aan met '+ Nieuw project'. Rapporten worden alleen binnen één project aan elkaar gekoppeld.",
        "Werkt u niet met projecten? Laat 'Zonder project' staan: u vindt de rapporten dan in de map 'Zonder project'. Een waterbodemonderzoek en bemestingswijzer die u samen uploadt, worden gekoppeld; uploadt u ze los van elkaar, zet ze dan samen in een project.",
      ],
      en: [
        "At the top, choose the project the reports belong to, or create one with '+ New project'. Reports are only paired within one project.",
        "Don't work with projects? Leave 'No project' selected: the reports then appear in the 'No project' folder. A sediment survey and fertilization guide uploaded together are paired; if you upload them separately, put them in one project together.",
      ],
    },
    shots: [{ image: "/assets/guide/step-organize.png", alt: { nl: "Project kiezen", en: "Choosing a project" } }],
  },
  {
    id: "upload",
    number: 5,
    page: "upload",
    group: { nl: "Bestanden uploaden", en: "Uploading files" },
    title: { nl: "Bestanden toevoegen", en: "Add files" },
    body: {
      nl: ["Selecteer de pdf's die u wilt uploaden, of sleep ze hierheen. U kunt meerdere rapporten tegelijk toevoegen en desgewenst hun naam aanpassen."],
      en: ["Select the PDFs you want to upload, or drag them here. You can add several reports at once and rename them if you like."],
    },
    shots: [{ image: "/assets/guide/step-upload.png", alt: { nl: "Upload-scherm", en: "Upload screen" } }],
  },
  {
    id: "check",
    number: 6,
    page: null,
    group: { nl: "Bestanden uploaden", en: "Uploading files" },
    title: { nl: "Uploaden en verwerken", en: "Upload and process" },
    body: {
      nl: [
        "Klik op 'Uploaden en verwerken'. Per bestand ziet u hoe ver het is: uploaden, wachten, verwerken, klaar. De verwerking gebeurt op de server, dus u kunt de pagina gerust sluiten.",
        "Het systeem vindt zelf de pagina's met het waterbodemonderzoek en de bemestingswijzer en leest de meetwaarden uit. Staan beide in één pdf, dan worden ze als twee rapporten gelezen.",
        "Een pdf die u eerder al uploadde, wordt herkend en niet opnieuw verwerkt. Mislukt een bestand, dan kunt u het opnieuw proberen.",
        "Als alles klaar is, ziet u hoeveel monsters aan een bemestingswijzer zijn gekoppeld. 'Naar analyse' opent de resultaten.",
      ],
      en: [
        "Click 'Upload and process'. For each file you see how far it is: uploading, waiting, processing, done. Processing runs on the server, so you can close the page.",
        "The system finds the pages with the sediment survey and the fertilization guide itself and reads the measured values. If both are in one PDF, they are read as two reports.",
        "A PDF you uploaded before is recognised and not processed again. If a file fails, you can try it again.",
        "When everything is done, you see how many samples were paired with a fertilization guide. 'Go to analysis' opens the results.",
      ],
    },
    shots: [{ image: "/assets/guide/step-check.png", alt: { nl: "Verwerking klaar", en: "Processing done" } }],
  },
  {
    id: "manual-entry",
    number: 7,
    page: "upload",
    group: { nl: "Bestanden uploaden", en: "Uploading files" },
    title: { nl: "Waarden zelf invoeren", en: "Entering values yourself" },
    body: {
      nl: [
        "Geen labrapport als pdf? Onder 'Waarden zelf invoeren' op de uploadpagina kunt u de meetwaarden ook zelf invoeren.",
        "'Handmatig invoeren' opent een formulier met één kolom per monster. 'Template downloaden' geeft een Excel-bestand met dezelfde parameters; vul het in en upload het met 'Ingevulde template uploaden'. Geef de invoer een naam en kies eventueel een project.",
        "De korrelverdeling kunt u invullen zoals het labrapport hem geeft: als cumulatieve reeks ('% kleiner dan … µm') op minerale delen of op droge stof, met een apart gemeten lutum (pipet of gravimetrisch) erbij. Heeft u alleen lutum, silt en zand, vul dan die drie in (als % van de minerale delen). Het systeem rekent de rest uit, net als bij een pdf. In het formulier staan de reeksen onder 'Andere notaties van de korrelverdeling tonen'.",
        "Bestaat een monsternaam al in het gekozen project, dan vraagt het systeem per monster wat er moet gebeuren: opslaan als nieuw monster (bijvoorbeeld 'MV01 (2)') of de waarden toevoegen aan het bestaande monster.",
        "De waarden worden gescoord zoals die uit een labrapport. Onder Bestanden staat de invoer als Excel-bestand, dat u kunt downloaden.",
      ],
      en: [
        "No lab report as a PDF? Under 'Enter values yourself' on the upload page you can enter the measured values yourself.",
        "'Enter by hand' opens a form with one column per sample. 'Download template' gives an Excel file with the same parameters; fill it in and upload it with 'Upload filled-in template'. Give the entry a name and choose a project if you like.",
        "You can enter grain size the way the lab report gives it: as a cumulative series ('% smaller than … µm') on mineral parts or on dry solids, with a separately measured lutum (pipette or gravimetric) beside it. If you only have clay (lutum), silt and sand, enter those three (as % of the mineral parts). The system calculates the rest, just as for a PDF. In the form the series are under 'Show other grain-size notations'.",
        "If a sample name already exists in the chosen project, the system asks what to do for each sample: save it as a new sample (for example 'MV01 (2)') or add the values to the existing sample.",
        "The values are scored like those from a lab report. Under Files the entry is kept as an Excel file you can download.",
      ],
    },
    shots: [
      {
        image: "/assets/guide/step-manual-panel.png",
        alt: { nl: "Waarden zelf invoeren", en: "Enter values yourself" },
        caption: {
          nl: "Onder 'Waarden zelf invoeren' kiest u het formulier of de Excel-template.",
          en: "Under 'Enter values yourself' you choose the form or the Excel template.",
        },
      },
      {
        image: "/assets/guide/step-manual-form.png",
        alt: { nl: "Formulier met één kolom per monster", en: "Form with one column per sample" },
        caption: {
          nl: "Eén kolom per monster; 'Andere notaties van de korrelverdeling tonen' opent de cumulatieve reeksen.",
          en: "One column per sample; 'Show other grain-size notations' opens the cumulative series.",
        },
      },
      {
        image: "/assets/guide/step-manual-clash.png",
        alt: { nl: "Monsternaam bestaat al", en: "Sample name already exists" },
        caption: {
          nl: "Bestaat een monsternaam al in het project, dan kiest u per monster wat er gebeurt.",
          en: "If a sample name already exists in the project, you choose what happens per sample.",
        },
      },
    ],
  },
  {
    id: "group",
    number: 8,
    page: "analyse",
    group: { nl: "Bestanden uploaden", en: "Uploading files" },
    title: { nl: "Ordenen", en: "Group samples" },
    body: {
      nl: [
        "Aangezien waterbodemonderzoeken en bemestingswijzers zich doorgaans in aparte bestanden bevinden, is het zeer belangrijk om ze per monster te groeperen voordat u ze analyseert.",
        "Sleep een monster naar een andere analysegroep om het daarheen te verplaatsen.",
        "Gebruik het prullenbak-icoon op een monsterkaart om een los monster te verwijderen.",
      ],
      en: [
        "Since sediment surveys and fertilization guides usually live in separate files, it's very important to group them per sample before analyzing.",
        "Drag a sample onto a different analysis group to move it there.",
        "Use the trash icon on a sample card to delete an individual sample.",
      ],
    },
    help: {
      nl: ["Sleep een monster naar een andere analysegroep om het te verplaatsen. Het potlood-icoon hernoemt een monster, het prullenbak-icoon verwijdert het."],
      en: ["Drag a sample onto another analysis group to move it. The pencil icon renames a sample, the trash icon deletes it."],
    },
    shots: [
      { image: "/assets/guide/step-group.png", alt: { nl: "Monsters groeperen", en: "Grouping samples" } },
      {
        image: "/assets/guide/step-group-delete.png",
        alt: { nl: "Monster hernoemen of verwijderen", en: "Renaming or deleting a sample" },
        caption: {
          nl: "Gebruik het potlood-icoon om een monster te hernoemen en het prullenbak-icoon om het te verwijderen.",
          en: "Use the pencil icon to rename a sample and the trash icon to delete it.",
        },
      },
    ],
  },
  {
    id: "pairing",
    number: 9,
    page: "analyse",
    group: { nl: "Bestanden uploaden", en: "Uploading files" },
    title: { nl: "Rapporten koppelen", en: "Pair reports" },
    body: {
      nl: [
        "Een waterbodemonderzoek (WBO) en de bijbehorende bemestingswijzer (BW) worden soms als twee losse bestanden geüpload. Zodra beide in hetzelfde project verwerkt zijn, zoekt het systeem per monsterpunt het bijpassende rapport en combineert beide automatisch tot één monster.",
        "Het gecombineerde monster vervangt de twee losse monsters in de lijst.",
        "Bij overlap telt de waarde uit het waterbodemonderzoek; organische stof is het gemiddelde van beide. In de scoreopbouw ziet u per waarde uit welk rapport hij komt.",
        "Past een rapport bij meer dan één ander rapport, bijvoorbeeld door een herziene versie, dan staat 'Koppeling kiezen' bij het project. Open het en kies welke rapporten bij elkaar horen.",
        "Onder 'Koppelingen' bij een project kunt u een koppeling ongedaan maken of zelf twee rapporten koppelen die niet automatisch gevonden worden.",
      ],
      en: [
        "A sediment survey (WBO) and its matching fertilization guide (BW) are sometimes uploaded as two separate files. Once both are processed in the same project, the system finds the matching report for each sampling point and combines the two into one sample automatically.",
        "The combined sample replaces the two separate samples in the list.",
        "Where both reports give a value, the sediment survey's value counts; organic matter is the average of the two. The score breakdown shows which report each value comes from.",
        "If a report matches more than one other report, for example because of a revised version, the project shows 'Choose pairing'. Open it and choose which reports belong together.",
        "Under 'Pairings' on a project you can undo a pairing, or pair two reports yourself that were not found automatically.",
      ],
    },
    help: {
      nl: ["WBO en BW van hetzelfde monsterpunt worden automatisch tot één monster gecombineerd. Onder 'Koppelingen' bij een project ziet u wat er gekoppeld is en past u dat aan."],
      en: ["The WBO and BW of the same sampling point are combined into one sample automatically. Under 'Pairings' on a project you can see what has been paired and change it."],
    },
    shots: [
      {
        image: "/assets/guide/step-pairing.png",
        alt: { nl: "Koppelingen bij een project", en: "Pairings on a project" },
        caption: {
          nl: "De knop 'Koppelingen' bij een geopend project.",
          en: "The 'Pairings' button on an opened project.",
        },
      },
      {
        image: "/assets/guide/step-pairing-panel.png",
        alt: { nl: "Het koppelingenvenster", en: "The pairings panel" },
        caption: {
          nl: "Welke rapporten tot één monster zijn gecombineerd; hier ontkoppelt u of koppelt u zelf.",
          en: "Which reports have been combined into one sample; here you unpair or pair by hand.",
        },
      },
    ],
  },
  {
    id: "results",
    number: 10,
    page: "analyse",
    group: { nl: "Resultaten", en: "Results" },
    title: { nl: "Resultaten", en: "Results" },
    body: {
      nl: [
        "Kies monsters of een heel project en start de analyse. Met 'Losse data' ziet u elk monster apart, met 'Gemiddelde' één gemiddeld monster.",
        "Het tabblad 'Overzicht' toont:",
        "• Gebruiksmogelijkheden: de score per toepassing. Klik een toepassing om de rest van het dashboard daarop te richten.",
        "• Geschiktheidsprofiel: de geselecteerde monsters vergeleken over alle toepassingen.",
        "• Rangschikking van monsters voor de gekozen toepassing.",
        "• Afstand tot specificatiegrens: per parameter hoe ver de monsters van de norm afzitten.",
        "Het tabblad 'Ruwe data en score' toont alle gemeten waarden per monster. Hier kunt u monsters hernoemen via het potlood-icoon op de monsterchip.",
      ],
      en: [
        "Choose samples or a whole project and start the analysis. 'Per sample' shows each sample separately, 'Average' shows one averaged sample.",
        "The 'Overview' tab shows:",
        "• Use possibilities: the score per application. Click an application to focus the rest of the dashboard on it.",
        "• Suitability profile: the selected samples compared across all applications.",
        "• Sample ranking for the chosen application.",
        "• Distance to specification limit: per parameter, how far the samples are from the norm.",
        "The 'Raw data and score' tab shows every measured value per sample. Here you can rename samples using the pencil icon on the sample chip.",
      ],
    },
    help: {
      nl: [
        "'Overzicht' toont scores per toepassing, het geschiktheidsprofiel, de rangschikking en de afstand tot de norm. Klik een toepassing om het dashboard daarop te richten.",
        "'Ruwe data en score' toont alle gemeten waarden per monster.",
      ],
      en: [
        "'Overview' shows scores per application, the suitability profile, the ranking and the distance to the norm. Click an application to focus the dashboard on it.",
        "'Raw data and score' shows every measured value per sample.",
      ],
    },
    shots: [
      {
        image: "/assets/guide/step-results-bar.png",
        alt: { nl: "Score per toepassing", en: "Score per application" },
        caption: {
          nl: "De score per toepassing, met onder elke toepassing het aantal criteria.",
          en: "The score per application, with the number of criteria under each one.",
        },
      },
      {
        image: "/assets/guide/step-results-radar.png",
        alt: { nl: "Vergelijking tussen monsters", en: "Comparison across samples" },
        caption: {
          nl: "Vergelijk de geselecteerde monsters over alle toepassingen.",
          en: "Compare the selected samples across all applications.",
        },
      },
      {
        image: "/assets/guide/step-results-distance.png",
        alt: { nl: "Afstand tot specificatiegrens", en: "Distance to specification limit" },
        caption: {
          nl: "Bekijk per toepassing en parameter hoe dicht een monster bij de specificatiegrens zit.",
          en: "See how close a sample is to the specification limit, per application and parameter.",
        },
      },
      {
        image: "/assets/guide/step-results-ranking.png",
        alt: { nl: "Rangschikking van monsters", en: "Sample ranking" },
        caption: {
          nl: "Kies een gebruiksdoel en bekijk de rangschikking van uw monsters op basis van de actieve score. 'Monster onvolledig' betekent dat de score op minder dan de helft van de criteria rust.",
          en: "Pick a use-case target and see your samples ranked by their active score. 'Sample incomplete' means the score rests on less than half of the criteria.",
        },
      },
    ],
  },
  {
    id: "score-detail",
    number: 11,
    page: "analyse",
    group: { nl: "Resultaten", en: "Results" },
    title: { nl: "Scoreopbouw", en: "Score breakdown" },
    body: {
      nl: [
        "Klik op het info-icoon naast een score om te zien hoe die tot stand komt.",
        "Elke toepassing heeft criteria: een parameter met een norm (minimum, maximum of bereik) en een weging. De score is het gewogen aandeel van de criteria waaraan het monster voldoet.",
        "Onder de score staat op hoeveel criteria hij rust, bijvoorbeeld 8 van 8. Een criterium zonder meetwaarde telt niet mee: het is onbekend, niet onvoldoende. Een hoge score die op weinig criteria rust is dus minder zeker. Rust een score op minder dan de helft van de criteria, dan staat er 'Monster onvolledig' bij.",
        "De tabel 'Beoordeelde criteria' toont per criterium de waarde, de norm, de weging, het resultaat en de afstand tot de norm. Klik op het pijltje voor een criterium om te zien hoe de waarde tot stand kwam: uit welk rapport en welke regel hij komt, of hij is omgerekend en, bij een monster uit twee rapporten, hoe die zijn gecombineerd.",
        "Onder 'Niet gemeten' staan de criteria waarvoor het monster geen waarde heeft.",
      ],
      en: [
        "Click the info icon next to a score to see how it is built up.",
        "Each application has criteria: a parameter with a norm (minimum, maximum or range) and a weight. The score is the weighted share of the criteria the sample meets.",
        "Under the score it says how many criteria it rests on, for example 8 of 8. A criterion without a measured value doesn't count: it is unknown, not failing. A high score resting on few criteria is therefore less certain. If a score rests on fewer than half of the criteria, it is marked 'Sample incomplete'.",
        "The 'Assessed criteria' table shows, per criterion, the value, the norm, the weight, the result and the distance to the norm. Click the arrow in front of a criterion to see where the value came from: which report and line, whether it was converted and, for a sample built from two reports, how they were combined.",
        "'Not measured' lists the criteria the sample has no value for.",
      ],
    },
    help: {
      nl: ["Klik op het info-icoon naast een score voor de criteria, normen en meetwaarden erachter. Een ontbrekende meetwaarde telt als onbekend, niet als onvoldoende."],
      en: ["Click the info icon next to a score for the criteria, norms and measured values behind it. A missing value counts as unknown, not as failing."],
    },
    shots: [
      {
        image: "/assets/guide/step-score-detail.png",
        alt: { nl: "Scoreopbouw van een toepassing", en: "Score breakdown for an application" },
        caption: {
          nl: "Per criterium de norm, de weging, het resultaat en de afstand tot de norm.",
          en: "For each criterion: the norm, the weight, the result and the distance to the norm.",
        },
      },
    ],
  },
  {
    id: "correct-value",
    number: 12,
    page: "analyse",
    group: { nl: "Resultaten", en: "Results" },
    title: { nl: "Waarde corrigeren", en: "Correct a value" },
    body: {
      nl: [
        "Is een waarde verkeerd uit het rapport gelezen? Open de scoreopbouw en klik op het potlood-icoon naast de waarde. Ontbreekt een waarde, klik dan onder 'Niet gemeten' op 'waarde toevoegen'.",
        "Vul de juiste waarde in en eventueel een toelichting, en klik op 'Correctie opslaan'. De scores en de waarden die ervan afhangen worden direct opnieuw berekend.",
        "Een gecorrigeerde waarde krijgt het label 'gecorrigeerd'. De correctie blijft gelden als het rapport opnieuw wordt verwerkt, tot u haar verwijdert met 'Correctie verwijderen'.",
        "Het label 'onwaarschijnlijk' staat bij een waarde die niet kan kloppen zoals hij is gerapporteerd, bijvoorbeeld een percentage onder 0 of een fijnere fractie die groter is dan een grovere. De app past zo'n waarde niet aan en telt hem mee in de score. Controleer het labrapport en corrigeer de waarde als hij verkeerd is gelezen. Het rapport noemt deze waarden onder 'Opmerkingen'. Een * bij lutum betekent dat lutum, silt en zand samen boven 100 % uitkomen omdat ze met verschillende methoden zijn gemeten; dat is geen fout, de uitleg staat onderaan.",
      ],
      en: [
        "Was a value misread from the report? Open the score breakdown and click the pencil icon next to the value. If a value is missing, click 'add value' under 'Not measured'.",
        "Enter the correct value and, if you like, a note, then click 'Save correction'. The scores and any values that depend on it are recalculated straight away.",
        "A corrected value gets the label 'corrected'. The correction keeps applying when the report is reprocessed, until you remove it with 'Remove correction'.",
        "The label 'implausible' marks a value that cannot be right as reported, for example a percentage below 0 or a finer fraction larger than a coarser one. The app does not change such a value and counts it in the score. Check the lab report and correct the value if it was misread. The report lists these values under 'Notes'. A * next to lutum means lutum, silt and sand add up to more than 100 % because they were measured with different methods; that is not an error, and the explanation is at the bottom.",
      ],
    },
    help: {
      nl: ["Verkeerd gelezen of ontbrekende waarde? Corrigeer hem in de scoreopbouw via het potlood-icoon. De correctie blijft gelden na opnieuw verwerken."],
      en: ["Misread or missing value? Correct it in the score breakdown with the pencil icon. The correction survives reprocessing."],
    },
    shots: [
      {
        image: "/assets/guide/step-correct-value.png",
        alt: { nl: "Een waarde corrigeren", en: "Correcting a value" },
        caption: {
          nl: "Het formulier toont ook wat het rapport oorspronkelijk gaf.",
          en: "The form also shows what the report originally gave.",
        },
      },
    ],
  },
  {
    id: "grain-size",
    number: 13,
    page: "analyse",
    group: { nl: "Resultaten", en: "Results" },
    title: { nl: "Korrelverdeling onvolledig", en: "Grain-size data incomplete" },
    body: {
      nl: [
        "Korrelgrootte weegt bij bijna elke toepassing het zwaarst. Is voor een monster geen volledige korrelverdeling (lutum, silt en zand) gevonden, dan staat 'Korrelverdeling onvolledig' op de monsterkaart en bij de selectie. Beweeg de muis erover om te zien wat er wel gevonden is.",
        "Een monster met lutum, silt en zand heeft het label 'Korrelverdeling compleet'. De rangschikking van monsters toont standaard alleen zulke monsters; vink 'Ook monsters zonder volledige korrelverdeling tonen' aan om de rest erbij te zien.",
        "De scores van zo'n monster zijn onbetrouwbaar. Controleer het labrapport: staat de korrelverdeling er wel in, voeg de ontbrekende waarden dan toe via 'Waarde corrigeren'.",
      ],
      en: [
        "Grain size weighs the most for almost every application. If no complete grain-size distribution (clay, silt and sand) was found for a sample, 'Grain-size data incomplete' appears on the sample card and next to the selection. Hover over it to see what was found.",
        "A sample with clay, silt and sand carries the label 'Complete grain size'. The sample ranking shows only such samples by default; tick 'Also show samples without complete grain size' to include the rest.",
        "That sample's scores are unreliable. Check the lab report: if it does contain the grain-size distribution, add the missing values using 'Correct a value'.",
      ],
    },
    help: {
      nl: ["Een waarschuwing op een monsterkaart betekent dat de korrelverdeling onvolledig is en de scores onbetrouwbaar zijn. Controleer het labrapport."],
      en: ["A warning on a sample card means the grain-size distribution is incomplete and the scores are unreliable. Check the lab report."],
    },
    shots: [
      {
        image: "/assets/guide/step-grain-warning.png",
        alt: { nl: "Korrelverdeling onvolledig", en: "Grain-size data incomplete" },
      },
    ],
  },
  {
    id: "what-if-norms",
    number: 14,
    page: "analyse",
    group: { nl: "Resultaten", en: "Results" },
    title: { nl: "Normen aanpassen", en: "Adjusting norms" },
    body: {
      nl: [
        "Met 'Normen aanpassen' boven de resultaten kunt u de grenzen van een criterium veranderen. Kies een toepassing, pas het minimum of maximum aan en klik op 'Opslaan'.",
        "De wijziging wordt opgeslagen voor uw account en geldt voor al uw analyses en rapporten, ook later, tot u op 'Terugzetten' (één criterium) of 'Alle normen terugzetten' klikt. Collega's en de standaardnormen merken er niets van.",
        "Liever in Excel? 'Download Excel-template' geeft alle criteria van alle toepassingen met hun standaardnorm; de kolommen voor eigen normen zijn leeg. Vul de gele kolommen in (een lege cel is de standaardnorm, 'geen' is helemaal geen grens) en kies 'Upload ingevulde template'. Het bestand vervangt al uw eigen normen, dus vul ook de eigen normen in die u wilt houden. Het tabblad 'Uitleg' legt dit uit in het Nederlands en Engels. Het bestand mag elke naam hebben. Staat er een fout in, dan noemt de melding het rijnummer en verandert er niets.",
        "Zolang er eigen normen actief zijn, staat er een gele melding boven de resultaten, heeft het criterium in de scoreopbouw het label 'aangepast' en vermeldt het rapport welke normen zijn aangepast. Is een standaardnorm gewijzigd sinds u uw norm opsloeg, dan staat dat in de melding.",
      ],
      en: [
        "With 'Adjust norms' above the results you can change a criterion's limits. Choose an application, change the minimum or maximum and click 'Save'.",
        "The change is saved for your account and applies to all your analyses and reports, also later, until you click 'Reset' (one criterion) or 'Reset all norms'. Colleagues and the default norms are not affected.",
        "Prefer Excel? 'Download Excel template' gives every criterion of every application with its default norm; the own-norm columns are empty. Fill in the yellow columns (an empty cell is the default norm, 'geen' means no limit at all) and choose 'Upload filled-in template'. The file replaces all your own norms, so also fill in the own norms you want to keep. The 'Uitleg' tab explains this in Dutch and English. The file may have any name. If it contains a mistake, the message names the row and nothing changes.",
        "While your own norms are active, a yellow notice sits above the results, the criterion carries the label 'changed' in the score breakdown, and the report lists which norms were changed. If a default norm changed since you saved yours, the notice says so.",
      ],
    },
    shots: [
      {
        image: "/assets/guide/step-norms-editor.png",
        alt: { nl: "Normen aanpassen", en: "Adjusting norms" },
        caption: {
          nl: "Kies een toepassing, pas het minimum of maximum aan en klik op 'Opslaan'. Met de knoppen rechtsboven werkt u in Excel.",
          en: "Choose an application, change the minimum or maximum and click 'Save'. The buttons at the top right let you work in Excel.",
        },
      },
      {
        image: "/assets/guide/step-norms-banner.png",
        alt: { nl: "Melding eigen normen", en: "Own norms notice" },
        caption: {
          nl: "Zolang er eigen normen actief zijn, staat deze melding boven de resultaten.",
          en: "While your own norms are active, this notice sits above the results.",
        },
      },
    ],
  },
  {
    id: "report",
    number: 15,
    page: "analyse",
    group: { nl: "Rapport", en: "Report" },
    title: { nl: "PDF-rapport", en: "PDF report" },
    body: {
      nl: [
        "Klik in de resultaten op 'Rapport' om een eigen PDF-rapport samen te stellen. Geef het een titel en kies welke monsters erin komen.",
        "Kies het detailniveau:",
        "• Samenvatting: scores per monster en toepassing. Geschikt om te delen met opdrachtgevers.",
        "• Gedetailleerd: kies daarnaast wat erin komt: de criteria en afstand tot de norm, alle meetwaarden naast elkaar in één tabel, en hoe waarden zijn berekend.",
        "Onder 'Toepassingen in detail' kiest u voor welke toepassingen de criteria en de afstand tot de norm worden getoond. Standaard is dat de beste toepassing per monster.",
        "Daarnaast kunt u grafieken, opmerkingen en 'Werkwijze en voorbehoud' meenemen. Onder 'Opmerkingen' staat per monster kort wat u moet controleren, zoals een onvolledige korrelverdeling of een onwaarschijnlijke waarde.",
        "Bekijk het resultaat in de live preview en klik op 'PDF opslaan of printen'.",
      ],
      en: [
        "In the results, click 'Report' to put together your own PDF report. Give it a title and choose which samples to include.",
        "Choose the level of detail:",
        "• Summary: scores per sample and application. Suitable for sharing with clients.",
        "• Detailed: also choose what goes in: the criteria and distance to the norm, all measured values side by side in one table, and how values were calculated.",
        "Under 'Uses in detail', choose which applications the criteria and the distance to the norm are shown for. By default it is each sample's best application.",
        "You can also include graphs, notes and 'Method and disclaimer'. 'Notes' lists briefly per sample what to check, such as incomplete grain-size data or an implausible value.",
        "Check the result in the live preview and click 'Save PDF or print'.",
      ],
    },
    help: {
      nl: ["Klik op 'Rapport' voor een PDF. 'Samenvatting' is geschikt voor opdrachtgevers; bij 'Gedetailleerd' kiest u zelf de criteria, meetwaarden en toepassingen."],
      en: ["Click 'Report' for a PDF. 'Summary' suits clients; with 'Detailed' you choose the criteria, measured values and applications."],
    },
    shots: [
      {
        image: "/assets/guide/step-report.png",
        alt: { nl: "Rapportwizard met live preview", en: "Report wizard with live preview" },
      },
    ],
  },
  {
    id: "files",
    number: 16,
    page: "files",
    group: { nl: "Bestanden", en: "Files" },
    title: { nl: "Documentarchief", en: "Document archive" },
    body: {
      nl: [
        "Op de pagina Bestanden staan al uw geüploade pdf's, gegroepeerd per project.",
        "Zoek op naam of status, filter en sorteer, en wissel tussen kaarten en rijen. 'PDF bekijken' toont de pdf hier; 'Openen' opent hem apart.",
        "Vink een of meer documenten aan en kies 'Toewijzen aan project' om ze naar een ander project te verplaatsen.",
        "Is de verwerking van een document mislukt, dan staat de reden op de kaart. 'Opnieuw verwerken' leest het rapport nogmaals in; uw correcties en namen blijven behouden en het rapport wordt opnieuw gekoppeld. Dezelfde knop verschijnt op de pagina Upload als u een pdf uploadt die er al is.",
        "Het rode kruisje op een kaart verwijdert het document en alle gegevens die eruit zijn gehaald.",
      ],
      en: [
        "The Files page lists all of your uploaded PDFs, grouped by project.",
        "Search by name or status, filter and sort, and switch between cards and rows. 'View PDF' shows the PDF here; 'Open' opens it separately.",
        "Tick one or more documents and choose 'Assign to project' to move them to another project.",
        "If processing a document failed, the reason is shown on its card. 'Process again' reads the report once more; your corrections and names are kept and the report is paired again. The same button appears on the Upload page when you upload a PDF that is already there.",
        "The red cross on a card deletes the document and all data extracted from it.",
      ],
    },
    help: {
      nl: ["Bekijk, zoek en open uw pdf's. Selecteer documenten om ze aan een project toe te wijzen. Verwijderen wist ook de gegevens van het document."],
      en: ["View, search and open your PDFs. Select documents to assign them to a project. Deleting also removes the document's data."],
    },
    shots: [
      {
        image: "/assets/guide/step-files.png",
        alt: { nl: "Documentarchief", en: "Document archive" },
      },
    ],
  },
];

export function getStepsForPage(pageId) {
  return STEPS.filter((step) => step.page === pageId);
}
