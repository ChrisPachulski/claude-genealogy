"""Find contact details, identity numbers and possibly living people in free text."""

from __future__ import annotations

###############
# Imports
###############

import functools
import html
import re
import unicodedata

###############
# Policy
###############

LIFESPAN_YEARS = 110    # years: anyone born this long ago or more counts as dead
ADULT_EVENT_YEARS = 94  # years: 110 less 16, so an adult event this old counts as dead
OLD_RECORD_YEARS = 75   # years: an address or document dated this long ago is history

MESSAGES = {
    "PRIVACY_EMAIL": "Possible email address or online handle must not be published.",
    "PRIVACY_PHONE": "Possible phone number must not be published.",
    "PRIVACY_STREET_ADDRESS": "Possible street address must not be published.",
    "PRIVACY_ID_NUMBER": "Possible identity or account number must not be published.",
    "PRIVACY_LIVING_PERSON": (
        "Possible living person in this text. State their death in the same sentence, "
        "or take them out."
    ),
}

###############
# Accents
###############


def unaccent(text: str) -> str:
    """Drop accents letter by letter, so notes typed without them still match."""
    plain = unicodedata.normalize("NFKD", text.translate(str.maketrans("łŁ", "lL")).replace("œ", "oe").replace("Œ", "Oe"))
    return "".join(mark for mark in plain if not unicodedata.combining(mark))


def loose(pattern: str, flags: int = re.I) -> re.Pattern[str]:
    """Compile a pattern for unaccented text, leaving character ranges as they are."""
    return re.compile(re.sub(r"(?<!-)[^\x00-\x7f](?!-)", lambda mark: unaccent(mark.group()), pattern), flags)


###############
# Vocabulary: people
###############

UPPER = "A-ZÀ-ÖØ-ÞĄĆĘŁŃŚŹŻŠŽ"
WORD = r"[\wÀ-ÿ'’-]"
NAME = rf"[{UPPER}]{WORD}+"
FULL_NAME = rf"{NAME}(?:\s+(?:[{UPPER}]\.|de|du|la|le|von|van|der|den|zu|{NAME})){{0,3}}\s+{NAME}"
GIVEN_WESTERN = (
    "aaron abigail adam adele adrian aidan aileen aimee alan alana albert alex alexander alexandra alfred alice alicia alison "
    "allan allen amanda amber amelia amy andrea andrew angela angus anita ann anna annabel anne annette annie anthony "
    "antony archie arlene arthur ashley audrey ava barbara barry beatrice becky belinda ben benjamin bernadette bernard "
    "beth bethany betty beverley beverly billy bob bobby bonnie brad bradley brandon brenda brendan brett brian bridget "
    "brittany bronwyn bruce bryan caitlin callum cameron carl carla carly carmen carol carole caroline carolyn cassandra "
    "catherine cathy catriona cecilia chad charlene charles charlie chelsea cheryl chloe chris christian christina "
    "christine christopher ciara cindy claire clare clifford colin colleen connie connor conor courtney craig crystal "
    "cynthia daisy dale damian dan daniel danielle darren dave david dawn dean deborah debbie debra deirdre denis denise "
    "dennis derek desmond diana diane dominic donald donna doreen doris dorothy doug douglas duncan dylan eamon edith "
    "edward edwin eileen elaine eleanor elizabeth ella ellen ellie elsie emily emma eric erica erin ernest ethan eva "
    "evan evelyn ewan faye felicity fergus fiona francis fraser fred frederick gail gareth gary gavin gemma geoff geoffrey "
    "george georgina gerald gerard gillian gina gladys glen glenda glenn gloria gordon graeme graham greg gregor gregory "
    "gwen hannah harold harriet harry hazel heather hector helen henry hilary holly howard hugh ian imogen ingrid irene "
    "iris isaac isabel isabella isla ivan ivy jack jackie jacob jacqueline jake james jamie jan jane janet janice jared "
    "jasmine jason jay jean jeff jeffrey jenna jennifer jenny jeremy jerry jesse jessica jill jim jimmy jo joan joanna "
    "joanne joe joel john johnny jon jonathan jordan joseph josephine josh joshua joy joyce juan judith judy julia julian "
    "julie justin karen karl kate katherine kathleen kathryn kathy katie katy kay keith kelly ken kenneth kenny kerry "
    "kevin kieran kim kimberly kirsten kirsty kristen kyle lachlan laura lauren laurie lawrence leah leanne lee leo leon "
    "leonard leslie lesley lewis liam lily linda lindsay lisa liz lloyd logan lois loretta lorna louis louise lucas lucy "
    "luke lydia lynda lynn lynne mabel madeleine madison maeve mairi malcolm mandy marcia marcus margaret maria marian "
    "marie marilyn marion marissa marjorie mark marlene martha martin marvin mary matt matthew maureen max maxine megan "
    "melanie melissa mhairi mia michael michelle mike mildred millie miranda miriam moira molly mona monica morag muriel "
    "murdo naomi natalie natasha nathan neil niall niamh nicholas nick nicola nicole nigel nina noah noel nora norma "
    "norman olive oliver olivia oscar owen pam pamela patricia patrick paul paula pauline peggy penelope penny peter "
    "phil philip phillip philippa phyllis polly rachel ralph randy ray raymond rebecca rhona rhys richard rick rita rob "
    "robert robin rodney roger roisin ronald ronnie rory rosemary ross roy ruby russell ruth ryan sally sam samantha "
    "samuel sandra sara sarah saskia scott sean shane shannon sharon shaun sheila shelley shirley siobhan sophia sophie "
    "stacey stanley stella stephanie stephen steve steven stewart stuart sue susan suzanne sylvia tammy tanya tara ted "
    "teresa terry theresa thomas tiffany tim timothy tina todd tom tommy toni tony tracey tracy travis trevor trish tyler "
    "una ursula valerie vanessa vera vernon veronica vicki victor vincent violet vivian vivien walter wanda warren wayne "
    "wendy wesley william yvonne zachary zoe zara aine aoife sinead oisin cormac declan padraig seamus eoin grainne "
    "alasdair shona netta beti nesta carys menna begw ifan ceri nia elin gwyneth bethan sioned emyr aled geraint alun "
    "ruairi donal maire padraic colm brigid aoibhinn cody cooper parker hunter tanner taylor morgan mckenzie destiny "
    "latoya tyrone jamal keisha darnell deshawn carlos jose luis maria juanita rosa elena sofia diego miguel tomas "
    "parveen priya raj ravi amit fatima mohammed ahmed yusuf aisha mei wei hiroshi kenji yuki kurt lorna marnie "
    "brianna brooke kayla haley hailey savannah sierra trent troy shawn dwayne duane rhonda roberta robyn sherry "
    "peggy polly tess tessa toby trudy ursula vince winston antonia emilia amalia noemi tamara vivienne lucia "
    "orla dafydd rhiannon sian megan huw gethin eluned ailsa eilidh hamish iain "
    "olwen mari glenys heulwen nerys gwilym idris ieuan tudur gord shirl raelene regula ortrud marie-ange "
    "skye euan ewen struan catrin angharad dilys mair eirian ffion llinos seren owain gruffydd iestyn rhodri tegan maisie "
    "freya poppy evie sienna phoebe beatrix matilda alfie freddie theo elijah mason jayden kai kian cillian fiadh saoirse "
    "caoimhe eabha tadhg fionn darragh cian ronan diarmuid muireann sorcha eimear orlaith mairead bronagh dervla fintan "
    "colum malachy huia ngaire aroha tane rangi hemi wiremu hine moana anahera aiden harper zoey addison aubrey skylar "
    "alyssa alexis brittney kaitlyn caitlyn makayla tonya latasha tamika ebony kendra krista kristin kristina stacy tracie "
    "dana darla marla sheryl cheri bernice earl leroy clyde floyd melvin elmer gladys agnes mildred thelma velma wilma "
    "xavier zachary sophia charlie elliot elliott jude rowan rosie millie tilly libby lottie "
    "amaury angele apolline armand aude auguste baudouin blandine claudette davy elsa estelle flavie flora gaelle gaston "
    "gerard gregoire gwendoline hortense huguette irene jade josephine leon lilou ludivine lydie marcelle mariette marthe "
    "maxence maya mireille nathan noel perrine philomene raymonde romuald rosalie samuel suzanne sylvette theophile tristan "
    "ugo ulysse vincent virgile yohann yvonne zelie thibaud loick maelys ambre lisa ethan gaspard leonie "
    "alina alois anton aloisia benedikt bertram carina carolin claudius cornelius corinna edgar elias elisa ella emmi "
    "ewald fabian frieda gerald gundula gustav hanna hannah heiderose heribert herta hilde ida ilka isolde jakob jannik "
    "jasmin jorn juergen julius kilian kira konstantin lara lennart liesel linus ludwig maike melina mia pia ramona ronny "
    "roswitha sascha selma sina steffi stephan thea walburga xaver hansruedi gottlieb hedi rosmarie vreni margrit "
    "adrien agathe agnes alain albane alexandre alexis alice aline amandine amelie anais andre antoine antonin arnaud "
    "arthur audrey aurelie aurore axel baptiste bastien beatrice benedicte benoit bernadette bertrand brigitte bruno "
    "camille capucine carine cecile cedric celine chantal charline christelle christiane christophe clara claude claudine "
    "clemence clement colette coralie corentin corinne cyril damien danielle delphine denis didier dominique edouard elise "
    "elodie eloise emilie emilien enzo eric estelle etienne eugenie fabien fabienne fabrice fanny florent florian francine "
    "franck francois francoise frederic gabriel gabrielle genevieve geraldine germaine ghislaine gilbert gilles ginette "
    "guillaume gwenaelle helene henri herve hugo ines isabelle jacques jeanne jeannine janine jeremie jerome jocelyne "
    "joel josette josiane julien juliette justine karine laetitia laure laurent lea leo liliane lionel loic lola louis "
    "luc lucie lucien ludovic maelle magali manon marcel margaux margot marguerite marine marius martine maryse mathieu "
    "mathilde mathis matthieu maud maxime melanie michel micheline mickael mireille monique morgane muriel myriam nadine "
    "nathalie nicolas noemie odette odile olivier oceane pascal pascale patrice paulette philippe pierre pierrette "
    "quentin raphael regine remi remy renaud rene renee robert roland romain romane roselyne sabine sandrine sebastien "
    "serge severine simone solene solange stephane sylvain sylvie theo therese thibault thibaut thierry thomas valentin "
    "valentine veronique victor violette virginie viviane xavier yann yannick yves yvette yvon zoe "
    "achim adelheid albrecht alexandra alfons almut andreas angelika anja anke anna annegret anneliese annemarie annette "
    "antje armin arne arno astrid axel barbel beate bernd bernhard bettina bianca birgit birte bjorn bodo brigitte britta "
    "burkhard carsten christa christel christian christiane christoph claudia clemens constanze cornelia dagmar daniela "
    "detlef dieter dietmar dietrich dirk dorothea eberhard eckhard edeltraud elena elfriede elisabeth elke emil erich "
    "erika erna ernst erwin eugen eva felix ferdinand finn florian franz franziska friedhelm friedrich fritz gabriele "
    "georg gerd gerda gerhard gerlinde gernot gertrud gisela gottfried gregor greta gudrun gunter gunther hannelore hannes "
    "hans harald hartmut hedwig heide heidi heike heiko heiner heinrich heinz helga hella helmut herbert hermann hildegard "
    "holger horst hubert ilona ilse ines inga inge ingeborg ingo ingrid irmgard jan jana jens joachim jochen johanna "
    "johannes jonas jorg josef julia juliane jurgen jutta kai karin karl karola karsten kaspar katharina kathrin katja "
    "katrin kerstin klara klaus konrad kurt lars lea lena leonie lieselotte lina lothar lotte luisa lukas lutz magdalena "
    "maja manfred manuela marc marcel marco margarete margit margot marianne marion markus marlies marta martina mathias "
    "matthias maximilian melanie merle michael michaela mirko monika moritz nadine nele niklas nils nina norbert olaf ole "
    "oskar otto pascal petra philipp rainer ralf raimund regina reinhard reinhold renate roland rolf rosemarie rudiger "
    "rudolf sabine sandra saskia sebastian siegfried sigrid silke silvia simon simone sonja stefan stefanie steffen "
    "susanne sven svenja sybille tanja theodor thorsten till tim timo tobias torsten traudl ulrich ulrike urs ursula ute "
    "uta uwe verena veronika volker waltraud werner wilfried wilhelm willi winfried wolfgang yvonne beat reto ueli"
)
GIVEN_POLISH = (
    "alina alojzy anastazja aniela apolonia bartek beniamin blazej bronislaw bronislawa czeslawa dionizy edmund eugeniusz "
    "eugenia felicja fryderyk gustaw honorata ignacy jarek jagoda jozefa karina kasia kazimiera klara klemens kornelia kuba "
    "laura lena leon leokadia longina lucjan malwina marlena nina oliwier olaf pola rozalia sandra sara szczepan tadek "
    "tomek tymon walenty wanda wiola witold wlodzimierz zdzislaw zdzislawa zosia zyta jola gosia ela basia ania asia "
    "krysia marysia bozenna aldona balbina bernard bolek dorian eryk ernest gerard henryka irmina "
    "adam adrian agata agnieszka albert aleksander aleksandra alicja amelia andrzej aneta anna antoni antonina "
    "arkadiusz artur barbara bartosz bartlomiej beata bogdan bogumila boguslaw bozena cecylia celina cezary czeslaw "
    "damian daniel danuta daria dariusz dawid dominik dominika dorota edward edyta elzbieta emilia ewa ewelina feliks "
    "filip franciszek gabriela genowefa grazyna grzegorz halina hanna helena henryk hubert igor ilona irena ireneusz "
    "iwona iza izabela jacek jadwiga jakub jan janina janusz jaroslaw jerzy joanna jolanta jozef julia julian justyna "
    "kacper kamil kamila karol karolina katarzyna kazimierz kinga klaudia krystian krystyna krzysztof ksawery lech "
    "leszek lidia liliana lucyna ludwik lukasz maciej magda magdalena maja malgorzata marcin marek maria marian marianna "
    "mariola mariusz marta martyna marzena mateusz michal mieczyslaw mikolaj milena miroslaw miroslawa monika natalia "
    "nikodem norbert ola oliwia olga oskar patrycja patryk pawel paulina piotr przemyslaw radoslaw rafal regina renata "
    "robert roman ryszard sebastian slawomir stanislaw stanislawa stefan stefania sylwester sylwia szymon tadeusz "
    "teresa tomasz urszula waclaw waldemar weronika wieslaw wieslawa wiktor wiktoria wladyslaw wojciech zbigniew zenon "
    "zofia zuzanna zygmunt"
)
GIVEN_AMBIGUOUS = frozenset(
    "april art august bill carol charlotte chester daisy dale dallas dawn dean faith florence frank georgia glen grace "
    "grant heather holly hope iris ivy jordan joy june lily lorraine marian mark may nancy olive pat rose ruby victoria "
    "skye mason jade ebony earl harper rowan noel jude dana pola ela asia theo poppy violet virginia will jan sam beat roman christian norman hunter parker cooper taylor morgan sierra savannah troy rosa urs till lea max penny robin ray jay lee scott kim ross warren wesley lewis "
    "logan kelly shannon regina marine olga".split()
)
SAINT_RE = loose(r"\b(?:st|ste|saint|sainte|sankt|santa|san|[śs]w|[śs]wi[ęe]t\w+|ss|hms|ns)\b\.?[\s-]*$"
)
TITLE_OR_STREET_RE = loose(
    r"\b(?:rue|place|quai|hôtel|palais|porte|pont|église|faubourg|boulevard|avenue|collège|couvent|ulic\w+|ul\.|plac|kościół|"
    r"fort|mount|lake|cape|port|king|queen|sir|lord|pope|emperor|empress|prince|princess|duke|earl of|bishop|"
    r"roi|reine|empereur|pape|duc|comte|évêque|könig\w*|kaiser\w*|papst|herzog\w*|graf|bischof|król\w*|cesarz\w*|książę)\s+"
    r"(?:de |du |des |la |le |l['’]|von |of )*$"
)
PLACE_NAME_RE = re.compile(
    r"\b(?:Street|Road|Lane|Avenue|Church|Chapel|Hall|House|Farm|Mill|County|Co|New|North|South|East|West|Saint|St|San|Santa|"
    r"Fort|Mount|Lake|River|Great|Little|Upper|Lower|High|Old|The|In|At|On|From|By|To|And|But|Of|For|After|Before|Bad|Sankt|"
    r"Census|Register|Registers|War|World|Regiment|Company|Times|News|Gazette|Herald|Post|Press|Mail|Kaiser|König|King|Queen|"
    r"Rue|Place|Saint-\w+|Nowa|Nowy|Stara|Stary|Wielk\w+|Mał\w+|Górn\w+|Doln\w+|Ship|SS|USS|HMS|Memorial|Party|Union|"
    r"January|February|March|April|May|June|July|August|September|October|November|December|January|Monday|Sunday|Easter|"
    r"Christmas|Januar|Februar|März|Mai|Juni|Juli|Oktober|Dezember)\b"
)
KIN_NAME_RE = loose(
    rf"\b(?i:nieces?|nephews?|cousins?|(?:great-?)*grand(?:son|daughter)|wife|husband|partner|sister|brother|son|daughter|aunt(?:ie|y)?|uncle|"
    rf"siostrzenic\w*|bratanic\w*|kuzyn\w*|wnu\w+|prawnu\w+|córk\w+|syn\w{{0,3}}|nièce|neveu|cousine?|petite?-fils|petite-fille|filleule?|"
    rf"nichte|neffe|enkel(?:in)?|urenkel(?:in)?|cousine?|tochter|sohn|schwester|bruder) ({NAME}(?: {NAME})?)", 0
)
PLACE_AFTER_RE = loose(
    r"^['’s]*[\s-]+(?:street|st|road|rd|avenue|ave|lane|church|chapel|school|hall|house|college|hospital|cemetery|bridge|"
    r"square|place|county|river|lake|island|castle|farm|mill|park|platz|straße|strasse|kirche|gasse|stra)\b"
)
KIN_EN = (
    r"(?:great-?\s?|grand-?|step-?|half-?|god)*(?:sons?|daughters?|child|children|niece|nephew|"
    r"nieces|nephews|mothers?|fathers?|parents?|aunts?|uncles?|sisters?|brothers?|siblings?)"
    r"(?:-in-law)?|grandkids?|kids|cousins?|wife|wives|husbands?|widow|widower|partner|twins?|"
    r"descendants?|descendents?|spouse|fianc[ée]e?|heirs?|relatives?|aunt(?:ie|y)|ex-(?:wife|husband)|nana|nan|gran|granny|grandad|"
    r"granddad|grandma|grandpa|dad|daddy|mum|mam|mom|mommy|mummy"
)
KIN_PL = (
    r"syn(?:a|em|owi|owie|ów|u|ami|ach|om|ek|owa|owej|ową)?|c[óo]r(?:ka|ki|ce|kę|ką|ek|kom|kami)|"
    r"(?:pra)*wnu(?:k|ka|czka|czki|czkę|czką|czce|czek|kowie|ków|ki|kiem|kowi|kom|częta|cząt)|"
    r"dziec(?:i|ko|ka|kiem|iom|mi)|brat(?:a|em|u|anek|anka|anica|anicy|anicą)?|braci(?:a|om|ą)?|"
    r"siostr(?:a|y|ze|ę|ą|zenica|zenicy|zeniec|zeńca|zenicą|zeńcem)|si[óo]str|kuzyn\w*|"
    r"żon(?:a|y|ie|ę|ą)|mąż|męż(?:a|em|owi)|wdow(?:a|y|ie|ę|ą|iec)|ciot\w+|cioci\w*|wuj\w*|stryj\w*|"
    r"matk(?:a|i|ę|ą)|matce|ojciec|ojc(?:a|em|u)|rodzic(?:e|ów|ami)|rodzeństw\w+|potom(?:ek|ka|kowie|"
    r"ków|kiem|kini)|mam(?:a|y|ie|ę|ą)|tat(?:a|y|ę|ą)|babci\w*|dziad(?:ek|ka|kiem|kowi)|zię(?:ć|cia|ciem)|szwagier\w*|szwagr\w+|narzeczon\w+|bliźni\w+|krewn\w+"
)
KIN_FR = (
    r"(?:arrière-)*(?:petite?s?-)?(?:fils|filles?|enfants?|neveux?|nièces?|cousine?s?)|frères?|"
    r"s(?:œ|oe)urs?|époux|épouse|mari|femme|veuve|veuf|tantes?|oncles?|mères?|pères?|grands?-(?:mère|"
    r"père|parents)|parents|descendante?s?|gendre|belles?-(?:fille|sœur|mère)|beaux?-(?:frère|fils|"
    r"père)|maman|papa|mamie|papi|papy|petite? derni(?:er|ère)|compagn(?:e|on)|conjointe?|filleule?|jumeaux|jumelles|héritiers?|héritières?"
)
KIN_DE = (
    r"(?:Ur|Groß|Gross)*(?:enkel(?:in|innen|s|n|kind|kinder|kindern|sohn|tochter)?|neffen?|nichten?|"
    r"cousins?|cousinen?|mutter|vater|eltern|tante|onkel)|Sohn(?:es)?|Söhnen?|Tochter|Töchtern?|"
    r"Kind(?:er|ern|es)?|Vettern?|Schwestern?|Bruders?|Brüdern?|Geschwistern?|Ehefrau|Ehemann|"
    r"Witwer?|Nachfahr(?:e|en|in)|Nachkomm(?:e|en|in)|Schwieger(?:sohn|tochter|mutter|vater)|"
    r"Schwager|Schwägerin|Lebensgefährt(?:e|in)|Patenkind|Zwillingen?|Oma|Opa|Mama|Papa"
)
KIN_RE = loose(rf"\b(?:{KIN_EN}|{KIN_PL}|{KIN_FR}|{KIN_DE})\b"
)
OLD_KIN_RE = loose(
    r"\bgreat-?\s?grand-?(?:mother|father|parent|aunt|uncle)s?\b|\barrière-grands?-(?:mère|père|parents)\b|"
    r"\bUr(?:ur)*gro(?:ß|ss)(?:mutter|vater|eltern)\b|\bpra(?:pra)*(?:dziad\w*|bab\w+)\b|\bancestors?\b"
)
PARENT_RE = loose(
    r"^(?:mothers?|fathers?|parents?|matk\w+|matce|ojc\w+|ojciec|rodzic\w+|mères?|pères?|parents|mutter|vater|eltern|"
    r"heirs?|héritier\w*|children|child|dzieci|enfants?|kinder\w*|widow|widower|wdow\w*|veuve|veuf|witwer?)$"
)
DESCENDANT_RE = loose(
    r"\b(?:(?:great-?\s?)*grand-?(?:sons?|daughters?|child|children|niece|nephew|nieces|nephews|kids?)|"
    r"great-?\s?(?:nieces?|nephews?)|descend[ae]nts?|"
    r"(?:pra)*wnu(?:k|ka|czka|czki|czkę|czką|czce|czek|kowie|ków|ki|kiem|kowi|kom|częta|cząt)|"
    r"potom(?:ek|ka|kowie|ków|kiem|kini)|"
    r"(?:arrière-)*petite?s?-(?:fils|filles?|enfants?|neveux?|nièces?)|descendante?s?|"
    r"(?:Ur)*(?:Groß|Gross)?enkel(?:in|innen|s|n|kind|kinder|kindern|sohn|tochter)?|"
    r"(?:Ur)*(?:Groß|Gross)(?:neffen?|nichten?)|Nachfahr(?:e|en|in)|Nachkomm(?:e|en|in))\b"
)
GREAT_DESCENDANT_RE = loose(
    r"\bgreat-?\s?(?:great-?\s?)*(?:grand-?)?(?:sons?|daughters?|child|children|niece|nephew|nieces|nephews)\b|\bpra\w*wnu\w+|"
    r"\barrière-\S+|\bUr\w*enkel\w*"
)
PARENT_OF_RE = loose(
    rf"\b(?i:mother|father|parents|godmother|godfather|mère|père|marraine|parrain|mutter|vater|patin|pate|matka|ojciec|"
    rf"(?:matka|ojciec) chrzestn\w+) (?:of |de |d['’]|von |)(?={FULL_NAME})", 0
)
FOREBEAR_OF_RE = loose(
    r"\b(?:(?:great-?\s?)*grand-?(?:father|mother|parents?|aunt|uncle) (?:of|to)|"
    r"great-?\s?(?:aunt|uncle) (?:of|to)|(?:direct )?(?:ancestors?|forebears?) of(?! the (?!present|current|late)\w+)|"
    r"(?:pra)*(?:dziad\w*|babci\w*|babk\w*) (?=obecn|dzisiejsz|[A-ZŁŚŻ]\w+)|przod\w+ (?=obecn|dzisiejsz|[A-ZŁŚŻ]\w+)|"
    r"(?:arrière-)*(?:bis|tris)?aïeule?s? (?:maternelle?s? |paternelle?s? )?(?:de|du|d['’])|(?:arrière-)*grands?-(?:père|mère|parents|oncle|tante) (?:de|du|d['’])|"
    r"anc[êe]tres? (?:de|du|d['’])|(?:Ur)*(?:Groß|Gross)(?:vater|mutter|eltern|onkel|tante) (?:von|der|des)|"
    r"(?:Vorfahr\w*|Ahn(?:e|en|in|herr|frau)?) (?:von|der|des))"
)
ROLE = (
    r"mrs?|miss|ms|lady|family|owners?|tenants?|occupiers?|occupants?|incumbent|vicar|rector|minister|pastor|priest|curate|"
    r"farmer|head\w*|mayor|president|secretary|holders?|generation|householder|chair\w*|editor|landlord|landlady|proprietor|"
    r"curator|miller|publican|baker|butcher|blacksmith|keeper|custodian|director|manager|teacher|organist|sexton|laird|"
    r"postmaster|postmistress|licensee|resident\w*|wife|husband|partner|"
    r"besitzer\w*|eigentümer\w*|inhaber\w*|bürgermeister\w*|pächter\w*|pfarrer\w*|wirt\w*|bauer|bäuerin|chef\w*|leiter\w*|"
    r"vorsitzend\w*|bewohner\w*|küster\w*|förster\w*|lehrer\w*|müller\w*|frau|"
    r"właściciel\w*|sołtys\w*|burmistrz\w*|wójt\w*|proboszcz\w*|dyrektor\w*|prezes\w*|gospod\w+|mieszkan\w+|lokator\w*|"
    r"propriétaires?|maire|bourgmestre|curé|locataires?|présidente?|exploitante?|directeur|directrice|gérante?|"
    r"héritiers?|heirs?|erben|spadkobierc\w*|boulang\w+|fermi\w+|occupante?s?|notaire|syndic|patronn?e?"
)
PRESENT_ROLE_RE = loose(
    rf"\b(?:present|current|jetzig\w*|heutig\w*|derzeitig\w*|obecn(?:y|a|ego|ej|emu|ym|ą|i|ych)) (?:{ROLE})\b|"
    rf"\bactuel(?:le)?s? (?:{ROLE})\b|\b(?:{ROLE}) actuel(?:le)?s?\b"
)
COLLECTIVE_RE = loose(
    r"^(?:our|your|unser\w*|nos|vos|nasz\w*)\s+(?:\w+\s+)?(?:fathers|children|brothers|sisters|parents|väter\w*|brüder\w*|"
    r"kinder\w*|enkel\w*|pères|mères|enfants|femmes|frères|dzieci|ojcowie|ojców|matki|brac\w*)$"
)
KEEPER_RE = loose(
    r"\b(?:\w*archiv\w*|archiw\w*|librar\w+|bibliot\w+|museums?|musée\w*|muze\w+|societ\w+|société\w*|towarzystw\w*|"
    r"record offices?|registry|universit\w+|uniwersyt\w+|familysearch|geneteka|gallica|commission|council|trust|ministry)\b"
)
FIRST_HAND_RE = re.compile(
    r"\b(?!He\b|She\b|They\b|It\b|Who\b|That\b|This\b|One\b)[A-Z][\w'-]+ (?:tells|told|showed|shows|emailed|messaged|sent|gave) (?:me|us)\b"
)
RECENTLY_RE = loose(
    r"\b(?:this (?:year|past \w+)|last (?:year|month|week|spring|summer|autumn|fall|winter|easter|christmas|\w+day)|phd|care home|"
    r"(?:a|one|two|three|four|five|six|few|couple of|\d) (?:years?|months?|weeks?|days) ago|"
    r"l['’](?:an|année|été|automne|hiver) (?:passée?|dernière?)|le mois dernier|cette année|il y a (?:un|deux|trois|quatre|cinq) (?:ans?|mois)|"
    r"letzte[ns]? (?:jahr|sommer|winter|herbst|frühjahr|monat|woche)|vor (?:einem|zwei|drei|vier|fünf) (?:jahre?n?|monate?n?)|"
    r"w (?:ubiegłym|zeszłym) (?:roku|miesiącu)|(?:rok|dwa lata|trzy lata) temu|latem tego roku)\b"
)
NOW_RE = loose(
    r"(?<!was )(?<!were )(?<!had )(?<!is )(?<!until )\b(?:now(?! (?-i:[A-Z][a-z]+)[,.])|today|currently|at present|nowadays|these days|this year|"
    r"last (?:year|month|week|spring|summer|autumn|fall|winter|easter|christmas)|"
    r"(?:is|are) now \w+(?:ed|en|wn) by|(?:is|are) now (?:in the hands|home to)|"
    r"heute|jetzt|derzeit|zurzeit|mittlerweile|letztes jahr|letzten \w+|dieses jahr|"
    r"obecnie|dziś|dzisiaj|teraz|w zeszłym roku|"
    r"to this day|bis heute|do dziś dnia|"
    r"aujourd['’]hui (?!détruit|disparu|une? |le |la |occup|transform|presque|entièrement|en partie|à demi|encore debout)|actuellement|désormais|maintenant|de nos jours|l['’]an dernier|l['’]année dernière|cette année)\b|"
    r"\b(?:he|she|who|they|(?-i:[A-Z]\w+)) (?:is|are) (?:still|now|today|currently)\b|"
    r"(?-i:\b[A-Z]\w+) still (?!stands|exists|remains|bears|shows|reads|hangs|survives|carries|lies|holds|keeps|gives|serves)\w+s\b|"
    r"\b(?:phd|doktorarbeit|doktorat|zoom call|blog|website|care home|retirement home|nursing home|pflegeheim|seniorenheim|"
    r"dom opieki|maison de retraite|ehpad|lockdown|covid\w*|pandemi\w+)\b"
)
ASIDE_RE = loose(
    r"\b(?:ask|interview\w*|check with|speak to|spoke (?:to|with)|talk(?:ed)? to|met|write to|wrote to me|email(?:ed)?|messag\w+ "
    r"(?:with|from|to)|contact(?:ed)?|question for|tells? (?:me|us)|told (?:me|us)|showed (?:me|us)|for me|"
    r"zapyta\w*|spyta\w*|napisa\w+ do|fragen|frag|nachfragen bei|liegt bei|demander à|voir avec|écrire à|"
    r"entretenue? par|fleurie? par|gepflegt von|parle encore|erzählt|tended by|looked after by|translat\w+ (?:\w+ ){0,3}by|fotografiert von|photographi\w+ (?:par|by)|"
    r"übersetz\w+ von|traduit\w* par|tłumaczy\w+|przechowuje|garde|sprawdzić z|wedding invitation)\b"
)
DNA_RE = loose(r"(?-i:\b\d+\s?cM\b)|\bkit (?:administered|managed|number|run)|\bDNA[- ](?:match|test|kit)\w*|\bDNA:|\btest ADN\b|\bspeichelprobe\b|\btest\w* DNA\b"
)
LIVING_WORD_RE = loose(
    r"\b(?:living (?:children|descendants?|relatives?|cousins?|heirs?|grandchildren)|żyjąc\w+|"
    r"descendants vivants|lebende\w* (?:nachkommen|verwandte\w*|kinder|enkel))\b"
)
HONORIFIC_RE = re.compile(rf"\b(?:Mr|Mrs|Ms|Miss|M\.|Mme|Mlle|Herr|Herrn|Frau|pan|pani|pana|panią|panem|Dr)\.?\s+(?:et Mme\s+)?{NAME}")
OWN_KIN_RE = loose(
    rf"\b(?:my|our|your|votre|vos|twoj\w*|m[óo]j|moj(?:a|e|ego|ej|emu|ą|ę|im)|moi|moich|nasz\w*|mon|ma|mes|notre|nos|"
    rf"mein(?:e|er|en|em|es)?|unser(?:e|er|en|em|es)?)\s+(?:{WORD}+\s+){{0,3}}?"
    rf"(?:{KIN_EN}|{KIN_PL}|{KIN_FR}|{KIN_DE})\b"
)
PERSON_RE = re.compile(
    rf"\b(?:he|she|they|who|ona|oni|która|który|elle|ils?|elles|qui|sie)\b|{NAME} still\b|{NAME} (?:is|are) \w+ing\b|{FULL_NAME}"
)
INSTITUTION_RE = loose(
    r"\b(?:archiv\w*|archiw\w*|librar\w+|bibliot\w+|museums?|musée\w*|muze\w+|societ\w+|société\w*|"
    r"towarzystw\w*|verein\w*|record offices?|registry|regist(?:er|rar)'?s? office|parafi\w+|paroisse|pfarr\w+|council|universit\w+|"
    r"uniwersyt\w+|université|institut\w*|instytut\w*|trust|commission|kommission|ministry|ministère|"
    r"urz[ąę]d\w*|mairie|standesamt|amt|cemetery|cmentarz\w*|cimetière|friedhof\w*|foundation|fundacj\w+|"
    r"familysearch|geneteka|gallica|diocese|diecezj\w+|bistum|\w*archiv\w*|centre|center|zentrum|hospital|"
    r"arolsen|heritage|gedenkstätte|mémorial|memorial)\b"
)

###############
# Vocabulary: life and death
###############

DEATH = (
    r"died|dies|to die|would die|dead|deaths?|deceased|(?<!z )d\.|buried|burials?|killed|shot|lost(?= (?:on |in )?\d)|the late|passed away|perished|"
    r"drowned|murdered|executed|lost at sea|fell at|did not survive|preceded in death|"
    r"widowed|nie żył\w*|dożył\w*|folgte (?:ihr|ihm)|todes\w+|przeżywszy|ne dépassa|"
    r"zm\.|zmar[łl]\w*|umar[łl]\w*|śmier\w+|zgon\w*|pochowan\w*|poleg\w+|zgin[ąęe]\w+|"
    r"nieżyj\w+|zamordowan\w+|rozstrzelan\w+|śp\.|"
    r"mort|morte|morts|mortes|mourut|meurt|décéd\w+|décès|inhumée?s?|enterrée?s?|feu (?=[A-Z])|feue|tuée?s?|"
    r"gest\.|gestorben\w*|starb(?:en)?|verstarb(?:en)?|verstorben\w*|verst\.|tod|todes|gefallen|fiel|"
    r"beerdigt|begraben|beigesetzt|umgekommen|ermordet|hingerichtet|selig\w*"
)
DEATH_RE = loose(rf"(?:(?<!\w)(?:{DEATH})(?!\w)|[†\N{{LATIN CROSS}}])"
)
DEATH_EVENT = (
    rf"{DEATH}|obituar\w+|funeral|probate|headstone|gravestone|nekrolog\w*|pogrzeb\w*|nécrologie|obsèques|"
    r"todesanzeige|trauerfeier"
)
KILLED_OTHER_RE = re.compile(rf"(?:killed|buried|outlived|survived) (?:(?:his |her |their |the )?{NAME}|her\b|him\b|them\b)")
OBJECT_RE = loose(
    r"\b(?:(?:for|to|with|told|tells|sent|gave|showed|shown|let|drove|met|helped|lent|asked) (?-i:me|us)|(?-i:mi|nam)|"
    r"m['’](?:a|ont)|nous (?:a|ont)|(?:hat|haben|hatte) (?:mir|uns)|(?:mir|uns) (?:hat|von|erzählt\w*|gezeigt|geschickt))\b"
)
HOME_KIN_RE = re.compile(
    r"(?<![\"“„«'‘] )\b(?:Dad|Mum|Mam|Mom|Nan|Nana|Gran|Grandad|Granddad|Grandpa|Grandma|Granny|Papa|Maman|Mamie|Papy|Oma|Opa)\b(?! [A-Z])|"
    r"\b[Oo]ur (?!Lady|Lord|Father|Saviour|Church|County|Town|Village|Parish|Family|Fathers)[A-Z][a-z]+\b(?! (?:Street|Road|Church))"
)
LIVING_CLAUSE_RE = loose(
    r"\b(?:who|der|die|qui|która|który|która|gdzie|where),? [^,.;]{0,50}\b(?:wohnt|lebt|mieszka|habite|vit|lives|resides|teaches|works)\b(?! on\b)"
)
PHOTO_CREDIT_RE = loose(
    r"\b(?:photo|photograph|image|picture|scan|foto|zdjęcie|cliché|bild)s?\b:?[^.]{0,20}\b(?:by|from|courtesy|collection|von|par|od)\b(?: of)?(?-i: [A-Z])|"
    r"\b(?:correction|details|news|query|comment|information|email|message|auskunft|hinweis|renseignements?|informacja|korrektur)\b"
    r" ?(?:from|by|von|durch|de|od|)(?-i: [A-Z])"
)
AT_PLACE_RE = loose(
    rf"{NAME}['’]s (?:\w+ )?(?:hall|hallway|kitchen|attic|loft|house|home|flat|apartment|garage|barn|shed|living room|sitting room|"
    rf"front room|spare room|bedroom|sideboard|mantelpiece|desk|album|bookcase|garden|hands|care|possession|wall|study|office|shop|"
    rf"farm|place|fridge|cupboard|drawer|safe)\b|\b(?:hall|hallway|kitchen|attic|loft|den|garage|living room|sitting room|front room|parlou?r|"
    rf"study|bedroom|flat|apartment|dining room) of {NAME}", 0
)
STANDS_RE = re.compile(r"\b(?:is|are|hangs|hang|sits|sit|lies|lie|stands|stand|lives|stays|keeps|belongs)\b")
AGE_BRACKET_RE = re.compile(rf"{NAME} \(\d{{2}}\)|{NAME}, \d{{2}} (?:ans|lat|lata|Jahre)\b(?! (?:nach|vor|später|après|plus|avant|po|przed))")
APPOSITION_RE = loose(
    r"^, (?:now |then )?(?:an? (?!(?:son|daughter|widow|native|farmer|labourer|soldier)\b)|the (?:current|present) |retired |étudiante? |"
    r"retraitée? |notaire |professeure? |architecte |médecin |infirmi\w+ |ingénieure? |agricult\w+ |(?:ein|eine) |emerytowan\w+ |student\w* |studentka )\w+"
)
MODERN_AUX_RE = re.compile(
    r"^,? (?:who )?(?:is \w+ing\b|has (?:a|an|the|it|them|promised|agreed|kindly|offered|got|his|her|kept)\b|(?:won['’]t|can|wants)\b|"
    r"is in (?:memory|assisted|hospital|care|a care|a nursing|her|his)\b|is (?:retired|away|home|happy|still|now)\b)"
)
GREAT_FOREBEAR_RE = loose(
    r"\b(?:her|his|their|son|sa|leur|jego|jej|sein\w*|ihr\w*) (?:great-?\s?(?:great-?\s?)*(?:grand-?)?(?:father|mother|uncle|aunt)|"
    r"arrière-\S+|Ur\w*gro(?:ß|ss)\w+|pra\w*(?:dziad\w+|bab\w+))\b"
)
RELATIVE_DATE_RE = loose(r"\b\w+ (?:years?|months?|weeks?) (?:earlier|later|before|after)\b|\b(?:lat|ans|jahre) (?:później|wcześniej|plus tard|später|zuvor)\b")
PRESENT_AUX_RE = loose(
    r"^,? (?:who )?(?:is|are|isn['’]t|has|have|hasn['’]t|won['’]t|can|wants|will|jest|ma|są|est|sont|ist|sind|hat) "
    r"(?!buried|named|recorded|listed|described|said|shown|given|called|the last|noted|missing|absent|mentioned|entered|entry|"
    r"supposed|believed|thought|known|found|first|not found|no |dead|pochowan|wymienion|zapisan|inhum|enterr|mort|décéd|nomm|cit|dit|"
    r"seated|standing|third|second|fourth|on the|listed|aged|just|a (?:witness|widow|widower|lodger|servant|boarder|labourer|visitor)|"
    r"begraben|verzeichnet|genannt|gestorben|eingetragen|als|ihm|ihr|den|die|das|der|sein|w spisie)\w*"
)
OTHERS_DEATH_RE = loose(
    r"(?:śmierci|śmiercią|zgonu|zgonie|pogrzeb\w*|deaths? of|mort d(?:e |['’])|décès d(?:e |['’])|tod(?:es)? (?:von|des|der)|"
    r"(?:where|when|how|that|before|after) (?:he|she|they|his \w+|her \w+) (?:had |was |were )?)\s*$"
)
ARCHIVE_WORK_RE = loose(
    r"\b(?:digiti[sz]\w+|digitali[sz]\w+|zdigitaliz\w+|numéris\w+|inscri\w+|classée?s?|listed|porte son nom|named after|skan\w*|re-?scan\w*|microfilm\w*|index\w*|indeks\w*|"
    r"verlegt|unveiled|restored|accessed|consulté\w*|abgerufen|dostęp\w*|datenbank|database|baza danych|base de données|erfasst|renamed|demolished|released|online)\b"
)
OLD_ERA_RE = loose(
    r"\b(?:first world war|great war|world war (?:i|one)|wwi|ww1|boer war|crimean war|napoleonic|civil war|1[5-9]th[- ]century|"
    r"erste[rn]? weltkrieg\w*|première guerre|grande guerre|pierwsz\w+ wojn\w+|i wojn\w+ światow\w+|xix w\w*|xix[e]? siècle|"
    r"(?:tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth) century|"
    r"1[5-9]\. jahrhundert\w*|powstani\w+ styczniow\w+|powstani\w+ listopadow\w+)\b"
)
AGE_RE = loose(r"(?:\baged?\b|\bim alter von|\bâgée? de|\bw wieku|, )\s?(\d{2,3})\b(?!\.)")
YEAR = r"(?:1[5-9]\d{2}|20\d{2})"
YEAR_RE = re.compile(rf"(?<![\d.,/-]){YEAR}(?!\d|#|[.,]\d|/\d{{3}})|(?<=\d[./-]){YEAR}(?!\d)")
LIFE_SPAN_RE = re.compile(rf"{YEAR}\s?-\s?(?:c\.\s?|ca\.?\s?|vers\s|um\s|ok\.\s?)?{YEAR}")
SHORT_BIRTH_RE = loose(r"\b(?:jg\.?|jahrgang|rocznik|class of|b\.|born|né en|née en) ?['’]?(?:[2-9]\d)\b(?![\d.]| [A-Z])")
BIRTH_RE = loose(
    rf"(?:\b(?:b\.|born|born:|née? (?:le \d|en \w|à [A-Z]|vers)|nées?|né\(e\)|ur\.|urodz\w+|geb\.|geboren\w*|"
    rf"birth|birthday|dob|d\.o\.b\.|date of birth|naissance|urodzin\w*|geburtstag|geburtsdatum|"
    rf"data urodzenia|rocznik|jahrgang|class of)(?!\w)|(?<!\w)\*)[^;\n]{{0,60}}?(?P<year>{YEAR})"
    rf"(?!\s?-\s?{YEAR})"
)
OPEN_SPAN_RE = loose(
    rf"(?P<year>{YEAR})\s?-\s?(?=[),;.\s]*$|\)|present\b|living\b|heute\b|today\b|obecnie\b|dziś\b|"
    rf"aujourd|\?)"
)
BRACKET_YEAR_RE = re.compile(rf"{NAME}\s?\((?P<year>{YEAR})\)")
PRESENT_LIFE_RE = loose(
    r"\b(?:"
    r"(?:still|now|currently|today|presently)\s+(?:alive|living|lives?|resid\w+|works?|working|runs?|"
    r"teach\w+|farms?|owns?|stud\w+|belongs?|based|retired|married|aged|in (?:his|her|their) \w+)|"
    r"(?<!to )(?<!would )(?<!could )(?<!did )(?<!not )(?<!must )(?<!the )(?:lives?|resides?)\s+(?:in|at|near|on|with|abroad|alone|just|outside|there|here|next|close|not|"
    r"quietly|between|around|nearby|over|across|down|up|out|by|under|within)\b(?!\s+(?:the )?(?:memor\w+|"
    r"legend))|"
    r"(?:is|are|'s) (?:still |now |currently |very much )*(?:alive|living|retired|studying|working|"
    r"expecting|engaged|with us|based|in (?:his|her|their) \w+(?:ties|0s))|"
    r"(?:he|she|who)(?: is|'s) (?:now |just |only |about )?\d{1,2}\b|(?:turned|turns|turning|will be) \d{1,2}\b|"
    r"(?<!was )(?<!were )\d{1,2} (?:years old|now)\b|who are \d|(?-i:\bI live|\b[Ww]e live)|la (?:trent|quarant|cinquant|soixant)aine|"
    r"(?:mitte|anfang|ende) (?:\w+zig|dreißig)|is (?:a |an )?(?:student|away|home to|finishing|coming)\b|\bstill (?:has|have|keeps?|"
    r"farms?|filing|sings?|runs?|goes)\b|"
    r"(?<!\bit )still (?!stands|exists|remains|bears|shows|reads|hangs|survives|carries|lies|holds|keeps|gives|serves)\w+s\b|"
    r"going strong|se souvient|remembers|recalls|erinnert sich|pamięta|przebywa|lebt noch|inzwischen \d{2}|"
    r"(?:il|elle|qui|(?-i:[A-Z]\w+),?) vient d(?:e |['’])|stamm(?:t|en)|jeszcze pamięta|"
    r"(?:who|he|she|and|now) (?:works|teaches|studies|volunteers|coaches|practises|practices) (?:as|at|for|in|with)\b|"
    r"mieszka(?:ją|m|my)?|żyj(?:e|ą|ący|ąca|ących|ącą)|pracuj(?:e|ą|ę)|studiuj(?:e|ą|ę)|uczy|uczęszcza|"
    r"ma (?:teraz |dziś |obecnie |już )?\d{1,2} lat\w*|skończy\w* \d{1,2}|"
    r"(?!figuruj|wyst[eę]puj|podaj|znajduj|odnotowuj|wskazuj|obejmuj|pokazuj|zachowuj)\w{3,}uj(?:e|ą)|prowadzi|trzyma|"
    r"opiekuje się|posiada|lat [6-9]\d|bewahrt|besitzt|hütet|pflegt|betreibt|unterrichtet|(?<!est )(?<!a )(?<!été )(?<!sont )(?<!ont )(?<!avait )(?<!était )(?:possède|conserve|détient|enseigne|"
    r"dirige|exploite)|est (?:étudiante?|retraitée?)|"
    r"habite(?:nt)?|vit|vivent|réside(?:nt)?|demeure(?:nt)? (?:à|au|en|rue|toujours|encore)|travaille(?:nt)?|"
    r"étudie(?:nt)?|toujours en vie|encore en vie|(?:il|elle|qui) (?:a|ont) (?:aujourd['’]hui |maintenant )?\d{1,2} ans|"
    r"lebt (?:in|im|heute|bei|mit|auf|am|an|dort|hier|seit|allein|jetzt|noch (?:in|bei|heute))|"
    r"leben (?:in|heute|dort|hier|noch heute)|wohnt|wohnen|wohnhaft(?! \d{4})|arbeitet|studiert|(?:ist|wird) (?:heute |jetzt )?\d{1,2} Jahre"
    r")\b"
)
HOME_VERB_RE = loose(
    r"\b(?:(?:wohnt|mieszka|mieszkają|habite|habitent) \w+|(?:lives|resides) (?:in|at|near|with|by|outside|next|abroad|just|over|"
    r"across|there|here)\b)"
)
PERSON_VERB_RE = re.compile(
    r"^,? (?!aus|als|das|des|bis|dans|sans|sous|vers|mais|puis|plus|pas|ses|les|ces|fils|alias|seems|records|tous|trois|leurs|stands)(?:also |now |still |just |regularly |often )?(?!was|has\b|is\b|as\b|does|this|his|its|afterwards|always|signs|appears|"
    r"gives|dies|marries|states|says|names|leaves|lies|rests|heads|occurs|figures|makes|witnesses|becomes|mentions|describes|"
    r"writes|refers|adds|notes|observes|remarks|quotes|charges|cites|relates|remains|besides|perhaps|thus|sometimes|pays|"
    r"brings|buys|sells|takes|receives|stands|sails|arrives|moves|enlists|serves|inherits|acts)[a-z]{2,}(?<!s)s (?!of\b)"
)
PRESENT_VERB_RE = loose(
    r"\b(?:who|he|she) (?:also |just |regularly |often |only )?(?!was|has|does|this|his|its|always|perhaps|thus|sometimes|besides|"
    r"signs|appears|gives|dies|marries|states|says|names|leaves|lies|rests|heads|occurs|figures|makes|witnesses|becomes|mentions|describes|writes|refers|adds|notes|observes|remarks|wills|"
    r"afterwards|quotes|charges|cites|relates|concludes|"
    r"is\b|as\b|us\b)[a-z]{2,}(?<!s)s\b"
)
RELATION_OF_RE = loose(
    r"\b(?:son|daughter|child|children|wife|widow|widower|husband|brother|sister|father|mother|twin|married|marries|"
    r"wed|and|to|syn|córka|żona|wdowa|mąż|brat|siostra|poślubi\w+|i|fils|fille|épouse|veuve|frère|sœur|époux|et|"
    r"sohn|tochter|ehefrau|witwe|bruder|schwester|verheiratet mit|und|of|de|des|von|der)\s+(?:of |de |d['’]|von |der |des )?$"
)
OLD_ACCOUNT_RE = re.compile(r"alien|discharge book|policy|insurance|bank|account|acct|konto|kont[ao]|compte|savings|rachun|pension", re.I)
DEATH_YEAR_RE = loose(rf"(?:(?<!\w)(?:{DEATH_EVENT})(?!\w)|[†\N{{LATIN CROSS}}])[^;]{{0,60}}?{YEAR}")
DEATH_BEFORE_RE = loose(rf"\b(?:last|first) (?:of \w+ |one )?to (?:die|go)\b.{{0,45}}$|(?<!\w)(?:{DEATH})(?:\s+(?!and\b|und\b|et\b|i\b){WORD}+){{0,5}}\s*$")
SURVIVOR_RE = loose(
    r"\b(?:surviv(?:ed by|ors|ing)|(?:loved|devoted|dear|cherished|proud) (?:\w+ )?(?:husband|wife|dad|mum|mom|father|mother|"
    r"gran\w*|nan\w*|brother|sister|uncle|aunt)|leaves (?:behind |a |his |her )|(?<!nie )pozostawi\w+|laisse (?:dans la peine|une?|son|sa|ses|deux|trois|quatre|cinq)|osieroci\w+|"
    r"ses enfants et petits-enfants|hinterlässt|trauern)\b"
)
CREDIT_RE = loose(
    r"\b(?:thanks (?:to|are due|go)|thank(?:s| you)?|grateful to|courtesy|(?:shared|supplied|provided|contributed|sent|"
    r"lent|kept|owned|treasured|inherited|scanned|transcribed|researched|"
    r"photographed|identified|confirmed|recalled) (?:to \w+ |on "
    r"|in |by email )?(?:by|from|to me|to us|me|us)|(?:told|given|found|written|taken|donated) (?:to )?(?:me|us)|information from|according to|remembers|recalls|"
    r"permission (?:of|from)|(?:in the )?possession of|belongs? to|passed (?:down )?to|"
    r"photo(?:graph)?s?:? (?:by|from|of|credit)?|contact|ask for|current owners?|present owners?|"
    r"dzięki|dziękuj\w+|uprzejmoś\w+|udostępni\w+|przekaza\w+|opowiada\w*|wspomina|według|zdjęcie|fot\.|"
    r"obecn\w+ właściciel\w*|w posiadaniu|kontakt|"
    r"merci|remerci\w+|autorisation de|collection (?:privée|particulière|de|familiale)|transmise? par|"
    r"communiquée? par|fournie? par|selon|raconte|se souvient|propriétaires? actuel\w*|contacter|"
    r"genehmigung|dank (?:an|geht|gilt|gebührt)|(?:vielen|herzlichen) dank|danke|zur verfügung gestellt|überlassen|laut (?-i:[A-Z])|erinnert sich|erzählt\w*|im besitz|"
    r"privatbesitz|heutige\w* (?:besitzer|eigentümer)\w*|kontakt)\b"
)

###############
# Vocabulary: contact details
###############

MAIL_HOSTS = (
    r"gmail|googlemail|hotmail|ymail|rocketmail|icloud|protonmail|btinternet|talktalk|virginmedia|"
    r"laposte|wanadoo|gmx|t-online|posteo|interia|bigpond|optusnet|sympatico|videotron|comcast|"
    r"bellsouth|sbcglobal|bluewin|skynet\.be|web\.de|wp\.pl|o2\.pl|onet\.(?:pl|eu)|orange\.fr|free\.fr|"
    r"sfr\.fr|neuf\.fr|outlook\.\w+|yahoo\.\w+|live\.\w+|aol\.com|me\.com|mac\.com|msn\.com|sky\.com|"
    r"eircom\.net|xtra\.co\.nz|proton\.me|freenet\.de|arcor\.de|poczta\.\w+|tlen\.pl|op\.pl|yahoo|aol|tiscali|"
    r"ntlworld|voo\.be|mailbox\.org|blueyonder|gmail\w*|"
    r"iinet|telstra|rogers\.com|shaw\.ca|telus\.net|verizon\.net|cox\.net|earthlink"
)
MAIL_HOST_RE = re.compile(rf"(?<![\w/])(?:{MAIL_HOSTS})(?!\w)", re.I)
AT_WORD = r"at|ag|ät|arrobase|arobaz|arobase|arobas|a commercial|małpa|malpa|małpka|malpka|klammeraffe|affenschwanz"
DOT_WORD = r"dot|ponc|pt|pkt\.|point|punkt|kropka|kropeczka|pkt"
TLD = (
    r"com|net|org|edu|info|biz|co|uk|ie|us|ca|au|nz|fr|be|ch|de|at|pl|eu|me|io|email|name|family|online|"
    r"lu|nl|it|es"
)
WRAPPED_AT_RE = re.compile(
    rf"\w\s*[\[({{<*_|~/\\-]+\s*(?:{AT_WORD}|@)\s*[\])}}>*_|~/\\-]+\s*\w|\w\s*[\[({{<]\s*(?:a|chez|bei|przy|na)\s*[\])}}>]\s*\w", re.I
)
HANDLE_RE = re.compile(
    r"(?<![\w/.\-=&?])(?:[a-z]{4,}[._-]?[a-z]*\d{1,4}[a-z]?|[a-z]{2,}_\w+|[A-Z][a-z]+(?:[A-Z]?[a-z]+)*\d{2,4}|[a-z]+\.[a-z]+\d{1,4})(?![\w/])|\w+#\d{4}\b|"
    r"\b(?:gg|gadu-gadu|icq)\b:? ?\d{5,}|\b(?:[Hh]andle|[Uu]ser ?name|[Ll]ogin|[Nn]ick|[Pp]seudo) (?:is|jako|als|est|ist|:) ?[\w.-]{5,}|"
    r"\b(?:[Dd]iscord|[Tt]elegram|[Ss]ignal|[Rr]eddit)\w* \w+[._]\w+|(?:gmail|googlemail|hotmail|yahoo|outlook|icloud)\.(?:com|fr|de|pl|co)\b|"
    r"\b\w+ (?:dot|point|punkt|kropka) \w+,? (?:chez|bei|na) \w+|"
    r"\b[a-z]{8,} (?:at|chez|bei|na|sur) (?:outlook|live|orange|free|sfr|yahoo|aol|sky|web|mail)\b|\(bei\)|"
    r"\b(?:[Tt]hreema|[Ss]nap|[Ww]ire)[\w-]*:? [\w.-]{6,}|\bmyheritage\.\w+/(?:member|profile)"
)
SHOUTED_AT_RE = re.compile(r"[a-z0-9._-]+ ?(?:AT|CHEZ|MAŁPA|ARROBA)(?: ?[a-z]+DOT[a-z]| [a-z][\w-]+)")
WORDED_MAIL_RE = re.compile(
    rf"[\w.+-]+\s+(?:{AT_WORD}|bei|chez|sur|na|w|@)\s+[\w-]+(?:\s+[\w-]+)?\s*[\[({{<*_-]*\s*(?:{DOT_WORD})\s*[\])}}>*_-]*\s*(?:{TLD})\b",
    re.I,
)
HANDLE_MAIL_RE = re.compile(
    rf"(?<![\w/])(?=[\w.+-]*[a-z])(?=[\w+-]*[._\d])[\w.+-]*\w\s+(?:{AT_WORD}|chez)\s+[\w-]+\s?\.\s?(?:{TLD})\b", re.I
)
GLUED_MAIL_RE = re.compile(rf"\w(?:at|ät|@)(?:{MAIL_HOSTS})(?:dot|punkt|point|kropka|\.)", re.I)
AT_NAMED_RE = re.compile(
    rf"\bat[ -](?:sign|symbol)\b|\barobase\b|\bmałpa\b[^.]{{0,40}}\bkropka\b|\bklammeraffe\b|"
    rf"\w\s+a\s?t\s+\w[\w\s-]{{1,20}}\s+d\s?o\s?t\s+\w", re.I
)
PROFILE_RE = re.compile(
    r"\b(?:m\.me|flickr\.com|pinterest\.\w+|\w+\.bsky\.social|bsky\.app|gw\.geneanet\.org|youtube\.com/@|reddit\.com/u|"
    r"instagram\.com|facebook\.com|linkedin\.com|x\.com|threads\.net|strava\.com)/?\S*|"
    r"\b(?:on|via|over|by|through|auf|über|sur|na|przez) messenger\w*\b|\bmessenger\w* is\b|"
    r"\b(?:contributor|member|pseudo(?: sur \w+)?|pm|dm|nick|username|user name|login|benutzername|nutzername|"
    r"użytkownik\w*|own profile)\b\s*:?\s*(?:is |ist |to )?[a-z][\w.-]{7,}\b(?<!contributor)",
    re.I,
)
AT_SIGN_RE = re.compile(rf"\w[\s+\"'()\[\]]{{1,4}}@[\s+\"'()\[\]]{{1,4}}[a-z][\w-]*\s?\.|[\w.]\s?@\s?[a-z][\w-]*\s?\.|(?<!\w)@[a-z_][\w.]*|\w@\w", re.I)
SPACED_RE = re.compile(r"(?<!\S)(?:\S\s){5,}\S(?!\S)")
SOCIAL_RE = re.compile(
    r"\b(?:facebook\w*|instagram\w*|insta|tiktok\w*|snapchat|linkedin|whats\s?app|skype|bluesky|mastodon|xing|"
    r"twitter|fb\.(?:com|me)|wa\.me|t\.me|linktr\.ee|nasza[- ]klasa|nk\.pl)\b",
    re.I,
)
SHARED_PAGE_RE = re.compile(r"\b(?:groups?|groupe|gruppe|grup[aęy]|society|museum|parish|village)\b", re.I)
USERNAME_RE = re.compile(
    r"\b(?:user\s?names?|users?|handle|screen name|nick|pseudo|login|benutzer(?:name)?|nutzer(?:name)?|"
    r"użytkowni\w+|utilisateur|compte|konto|account|profil\w*|telegram|signal|discord|messenger|threads|"
    r"reddit|ancestry|myheritage|geneanet)\b[^.\n]{0,24}?(?<!\w)(?=[\w.-]*[a-z])(?=[\w.-]*[\d_])[\w.-]{4,}",
    re.I,
)
URL_RE = re.compile(r"\b(?:https?://|www\.)\S+", re.I)

PHONE_LABEL = (
    r"tel|tél|telephone|téléphone\w*|telefon\w*|telephones?|phone[ds]?|mobile|mob|cell|cellphone|landline|"
    r"area code|indicatif|vorwahl|kierunkowy|répondeur|poste direct|fax|call|calls|ring|rings|text|texts|sms|dial|whats\s?app|signal|telegram|viber|reach(?:ed)?|voicemail|"
    r"answerphone|kom|kom[óo]rk\w+|dzwoń\w*|dzwoni\w+|zadzwoń\w*|zadzwoni\w+|"
    r"portable|appel\w*|joindre|joignable|fixe|gsm|natel|ligne|handy\w*|mobil\w*|festnetz\w*|anruf\w*|ruf|"
    r"rufnummer|erreichbar|erreich\w+|durchwahl|voice\s?mail|left (?:a )?message|lm for|"
    r"(?:her|his|their|my|our|new|home|work|daytime|evening|best) (?:number|no)|son numéro|mon numéro|ihre nummer|seine nummer|meine nummer|"
    r"jej numer|jego numer|mój numer"
)
PHONE_LABEL_RE = re.compile(rf"\b(?:{PHONE_LABEL})\b", re.I)
REFERENCE_RE = re.compile(
    r"(?<!['’])\b(?:nos?|nrs?|num|folios?|fols?|ff?|pages?|pp?|pieces?|items?|entr(?:y|ies)|certificates?|cert|refs?|"
    r"reference|film|microfilm|roll|reel|images?|dgs|gs|volumes?|vols?|box|plots?|graves?|service|"
    r"regimental|army|files?|case file|claim|dossier|teczka|digital folder|folder|naid|register|schedule|serial|catalogue|inventory|accession|ark|"
    r"nr\s?akt|sygn|sygnatura|akt|aktu|akta|camp number|prison number|service number|poz|zesp|zespół|zespol|jednostka|skan|strona|str|s|karta|k|"
    r"cote|registre|acte|matricule|vue|vues|liasse|inventaire|n|n°|"
    r"signatur|akte|bestand|inventar|blatt|bl|bd|band|seite|urkunde\w*|häftlings\w*|prisoner|numer obozowy|"
    r"id|doc|document|dokument\w*|reg|kat|census|rg|ho|wo|adm|bmd|gro)\b[\s.:#°n-]{0,5}(?:[A-Z]{1,5}[\s/.-]?)?$",
    re.I,
)
DIGIT_RUN_RE = re.compile(r"(?<![\w/.,£$€-])(?:\+\s?)?\(?\+?\d(?:[ .\-/()]{0,3}\d){5,16}(?![\w/])")
DIGIT_WORD = (
    r"zero|oh|nought|one|two|three|four|five|six|seven|eight|nine|double|triple|"
    r"zéro|deux|trois|quatre|cinq|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|vingt|trente|"
    r"quarante|cinquante|soixante|"
    r"jeden|dwa|trzy|cztery|pięć|sześć|siedem|osiem|dziewięć|\w+dzieścia|\w+dzieści|\w+dziesiąt|\w+set|"
    r"null|eins|zwei|zwo|drei|vier|fünf|sechs|sieben|acht|neun|\w+zig"
)
SPOKEN_DIGITS_RE = re.compile(rf"(?:\b(?:{DIGIT_WORD})\b(?:[\s,.-]|et|und)*){{6,}}", re.I)
UNIT_AFTER_RE = re.compile(
    r"^\s*(?:people|inhabitants|acres|pounds|dollars|marks?|mark|francs?|zł\w*|rubl\w*|reichsmark|"
    r"mieszkańc\w*|habitants|einwohner\w*|tons?|bricks|%|names|records)\b",
    re.I,
)

###############
# Vocabulary: identity numbers
###############

MODERN_ID_LABEL = (
    r"national insurance|ss\s?#|ss no|sozialvers\w*|ni (?:number|no)|nino|nhs|social security|ssn|social insurance|sin|medicare|"
    r"medicaid|upn|pupil number|prov(?:isional|\.) licen[cs]e|child benefit|discharge book|health services|dow\. ?os|"
    r"pi[èe]ce d['’]identit[ée]|permis|tax (?:file|id|number|reference)|tfn|ird|nhi|ppsn?|utr|health (?:card|number|insurance)|"
    r"pesel\w*|nip|regon|dow[óo]d\w* osobist\w+|dow[óo]d\w*|"
    r"s[ée]curit[ée] sociale|s[ée]cu|nir|carte (?:d['’]identit[ée]|vitale|nationale)|cni|num[ée]ro fiscal|spi|"
    r"registre national|niss|avs|ahv\w*|\w*ausweis\w*|perso|steuer\w*|identifikationsnummer|mutuelle|caf|allocataire|"
    r"assurance maladie|carte d['’]assurance\w*|n\.\s?i\.|rsi|social welfare|pension (?:no|number|book)|chi (?:no|number)|crn|centrelink|phn|s/c|a/c|soc\.? sec\w*|"
    r"(?:life )?insurance (?:policy|number|no|card)|policy|(?:biometric|residence|work) permit|medical card|n° national|numéro national|"
    r"national (?:register number|number|id)|ine|e-?card|st\.?-?nr|driver number|nr albumu|ekuz|nin|prawa wykonywania|permis n|unique taxpayer|tax ref|"
    r"dva|dod id|va claim|c-?file|military id|alien (?:number|registration)|green card|zus|krus|nfz|znak sprawy|"
    r"kvnr|kv-?nr|aok|barmer|identity card|id card|student (?:id|card|number)|employee (?:id|number)|payslip|"
    r"standing order|przelew\w*|pay \w+ direct|überweis\w+|virement|abn|acn|gst|bsb|"
    r"id-?nr|idnr|rentenversicherung\w*|sozialversicherung\w*|sv-?nummer|svnr|sv-?nr|versicherten\w*|"
    r"versicherungsnummer|krankenkass\w*|krankenversicher\w*|"
    r"(?:bank|savings|current|checking|cheque) account|bank (?:details|transfer)|account (?:no|number|details|ending)|giro account|bankverb\w+|acct|routing|sort code|iban|bic|konto\w*|kont[ao]|rachun\w+|rib|compte|blz|bankverbindung|"
    r"credit card|debit card|savings|girokonto|"
    r"driving licen[cs]e|driver['’]?s? licen[cs]e|h&c|health and care|dl|licen[cs]e (?:no|number)|permis de conduire|"
    r"prawo jazdy|prawa jazdy|f[üu]hrerschein\w*"
)
OLD_ID_LABEL = r"passport\w*|paszport\w*|passeport\w*|reisepass\w*|pass-?nr|kennkarte\w*"
MODERN_ID_RE = re.compile(rf"\b(?:{MODERN_ID_LABEL})(?!\w)", re.I)
OLD_ID_RE = re.compile(rf"\b(?:{OLD_ID_LABEL})\b", re.I)
ID_TOKEN_RE = re.compile(r"(?<!\w)[A-Z0-9](?:[ .\-/]{0,3}[A-Z0-9]){4,33}[a-z]?(?!\w)")
SHAPED_ID_RE = re.compile(
    r"\b(?:\d{2}-\d{4}-\d{7}-\d{2,3}|[A-CEGHJ-PR-TW-Za-ceghj-pr-tw-z][A-CEGHJ-NPR-TW-Za-ceghj-npr-tw-z][ -]?\d{2}[ -]?\d{2}[ -]?\d{2}[ -]?[A-Da-d]"
    r"|\d{6} \d{8}|\d{8} / \d{2}-\d{2}-\d{2}|\d{2}-\d{2}-\d{2} ?[/,] ?\d{8}|\d{2} \d{4} \d{7} \d{2,3}"
    r"|[12]\d{2}(?:0[1-9]|1[0-2])(?:\d{2}|2[AB])\d{6}(?:\d{2})?"
    r"|756[. ]?\d{4}[. ]?\d{4}[. ]?\d{2}"
    r"|\d{2}\.\d{2}\.\d{2}[- ]\d{3}[.-]\d{2}"
    r"|\d{2} ?\d{6} ?[A-Z] ?\d{3}"
    r"|[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?"
    r"|[12] \d{2} (?:0[1-9]|1[0-2]) (?:\d{2}|2[AB]) \d{3} \d{3}(?: ?\d{2})?"
    r"|\d{2}-\d{2}-\d{2},? (?:\w+ ){0,3}\d{8}"
    r"|[A-Z]{5}\d{6}[A-Z]{2}\d?[A-Z]{2})\b"
)

###############
# Vocabulary: addresses
###############

STREET_EN = (
    r"Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Boulevard|Blvd|Court|Ct|Way|Place|Pl|Terrace|Ter|Tce|"
    r"Close|Crescent|Cres|Gardens|Gdns|Grove|Row|Mews|Square|Sq|Walk|Rise|Parade|Pde|Circle|Cir|Parkway|"
    r"Pkwy|Highway|Hwy|Trail|Loop|Pike|View|Green|Hill|Park|Quay|Wharf|Gate|Mount|Croft|Brae|Wynd|Vale|"
    r"Esplanade|Alley|Turnpike|Heights|Meadows?|Fields?|Ridge|Run|Path|Villas|Buildings|Cottages"
)
ADDRESS_EN_RE = re.compile(
    rf"(?<![\w£$€/.,-])(?P<number>\d{{1,6}})\s?[A-Za-z]?(?:\s?[-/]\s?\d{{1,5}}[A-Za-z]?)?,?\s+"
    rf"(?:(?:[NSEW]{{1,2}}\.?|[{UPPER}][\w'’.-]*|\d{{1,3}}(?:st|nd|rd|th)|of|the|de|la|and)\s+){{1,5}}"
    rf"(?:{STREET_EN})\b"
)
ADDRESS_NUMBERED_RE = re.compile(
    rf"(?<![\w£$€/.,-])(?P<number>\d{{1,6}})\s+(?:[NSEW]\.?\s+)?\d{{1,3}}(?:st|nd|rd|th)\s+(?:{STREET_EN})\b"
)
ADDRESS_LOWER_RE = re.compile(
    r"(?<![\w£$€/.,-])(?P<number>\d{1,6})[a-z]?\s+(?:(?!(?:the|a|an|this|that|of|in|on|down|along|to|from|by|"
    r"his|her|their|into|up|off|and|at|he|she|they|every|miles?|yards?|years?|months?|houses?|or|with|was|"
    r"were|for)\b)[\w'.-]+\s+){1,3}(?:street|avenue|road|lane|drive|boulevard|crescent|terrace)\b",
    re.I,
)
PO_BOX_RE = re.compile(
    r"\b(?:P\.?\s*O\.?\s+BOX|GPO Box|Locked Bag|RMB|R\.?R\.?|Rural Route|Postfach|skr\.? poczt\w*\.?|BP|"
    r"Boîte postale)\s+(?:#\s?)?\d+[A-Z-]*\b",
    re.I,
)
ROAD_FR = (
    r"rue|rang|côte|avenue|av\.?|boulevard|boul\.|bd\.?|blvd|place|pl\.|chemin|ch\.|impasse|imp\.|all[ée]es?|all\.|"
    r"route|rte\.?|quai|cours|square|r[ée]sidence|r[ée]s\.|lotissement|lot\.|hameau|sentier|passage|faubourg|"
    r"fg|cit[ée]|clos|mont[ée]e|venelle|ruelle|esplanade|promenade|traverse|chauss[ée]e|via|calle|carrer"
)
ADDRESS_FR_RE = re.compile(
    rf"(?<![\w/.,-])(?P<number>\d{{1,5}})\s?(?:bis|ter|quater|[A-D]\b)?\s?,?\s+(?:[NSEW]\.? )?(?:{ROAD_FR})\s+\S*[\wÀ-ÿ]", re.I
)
ADDRESS_FR_SHORT_RE = re.compile(rf"(?<![\w/.,-])(?P<number>\d{{1,3}})\s?(?:bis|ter)?,? r\. (?:du |de |des |la |le |d['’]|l['’])*[{UPPER}]")
ADDRESS_FR_TAIL_RE = re.compile(
    rf"\b(?:rue|avenue|boulevard|chauss[ée]e|place|chemin|route|impasse|quai)\s+(?:(?!en\b|le\b|au\b|du \d|vers\b|"
    rf"d[èe]s\b|depuis\b|avant\b|apr[èe]s\b)[\wÀ-ÿ.'’-]+\s+){{1,5}}?(?P<number>\d{{1,4}})[A-Za-z]?\b(?!\s?(?:ans|janv|"
    rf"f[ée]v|mars|avril|mai|juin|juil|ao[ûu]t|sept|oct|nov|d[ée]c))",
    re.I,
)
ADDRESS_PL_RE = re.compile(
    r"\b(?:ul\.?|ulic(?:a|y|ę|ą)|al\.|ale(?:ja|je|i|ję|jach)|pl\.|plac(?:u|em)?|os\.|osiedl(?:e|u|em)|ryn(?:ek|ku)|"
    r"skwer\w*)\s+(?:[\w.'’-]+\s+){0,5}?(?P<number>\d{1,4})\s?[A-Za-z]?\b(?!\.\d|\s?(?:r\.|roku|stycz|lut|mar|"
    r"kwie|maj|czerw|lip|sierp|wrze|paźdz|list|grud))",
    re.I,
)
ADDRESS_DE_RE = re.compile(
    rf"(?:\b[{UPPER}][\wäöüß.-]*(?:straße|strasse|str\.|weg|gasse|gässchen|platz|allee|damm|ufer|steig|stieg|"
    rf"chaussee|ring)|\b(?:Straße|Strasse|Str\.|Weg|Gasse|Platz|Allee|Chaussee|Ring))\s+"
    rf"(?P<number>\d{{1,4}})\s?[a-z]?\b(?!\.\s?\w)"
)
ADDRESS_DE_PREP_RE = re.compile(
    rf"\b(?:Am|An der|An den|An dem|Im|In der|In den|Auf der|Auf dem|Unter den|Zum|Zur|Hinter der|Hinter dem|Beim|"
    rf"Vor dem)\s+(?!(?:Jahre?|Alter|Band|Blatt|Akte|Grab|Reihe|Feld|Bestand|Heft|Kapitel|Seite|Regiment|"
    rf"Register|Haus|Block|Fach|Karton|Nr)\b)(?:[{UPPER}][\wäöüß-]+\s+){{1,2}}(?P<number>\d{{1,3}})\s?[a-z]?\b"
    rf"(?!\.|\s(?:Jahre|Uhr|Kinder))"
)
UK_POSTCODE_RE = re.compile(
    r"\b(?:[A-Z]{1,2}\d[A-Z\d]?|GIR) \d[ABD-HJLNP-UW-Z]{2}\b|\b[a-z]{1,2}\d{1,2}[a-z]? (?!\d(?:st|nd|rd|th)\b)\d[abd-hjlnp-uw-z]{2}\b|"
    r"\b[A-Z][a-z]+ [A-Z]{1,2}\d{1,2}(?=[.,]|$)"
)
CITY_CODE_RE = re.compile(
    r", (?!Gazette|Film|Roll|Seite|Page|Blatt|Karte|Item|Entry)[A-Z][a-z]+(?: [A-Z][a-z]+)? \d{5}(?=[.,)]|$)|"
    r", (?i:WASH|CALIF|MASS|CONN|TENN|MICH|MINN|WIS|ILL|PENNA?|TEX|FLA|ARIZ|COLO|OKLA|NEBR?|KANS|ORE|IND|MO|WYO)\.? \d{5}(?=[.,)]|$)"
)
IE_POSTCODE_RE = re.compile(r"(?:^|,|\bCo\.? \w+,?|\bDublin(?: \d+)?,?|\b[Ee]ircode\b.{0,40})\s*[AC-FHKNPRTV-Y]\d[0-9W] ?[0-9AC-FHKNPRTV-Y]{4}\b")
GLUED_POSTCODE_RE = re.compile(r",\s*[A-Z]{1,2}\d{1,2}[A-Z]?\d[ABD-HJLNP-UW-Z]{2}\b")
HOUSE_LINE_RE = re.compile(rf"(?:^|[,;:]\s*)(?:{NAME}[\s-]+)?[{UPPER}][\w'’-]+ \d{{1,3}}, {NAME},? (?:ask for|key)|(?:^|,\s*)\d{{1,3}} {NAME}, {NAME}, ")
CA_POSTCODE_RE = re.compile(r"\b[ABCEGHJ-NPRSTVXY]\d[A-Z][ -]?\d[A-Z]\d\b")
US_STATE = (
    r"A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|"
    r"W[AIVY]|Alabama|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Idaho|Illinois|"
    r"Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|"
    r"Missouri|Montana|Nebraska|Nevada|New \w+|Ohio|Oklahoma|Oregon|Pennsylvania|Tennessee|Texas|Utah|Vermont|"
    r"Virginia|Washington|Wisconsin|Wyoming"
)
US_ZIP_RE = re.compile(rf"\b[{UPPER}][\w.'’-]+,? (?:{US_STATE})\.?,? \d{{5}}(?:-\d{{4}})?\b(?!/)")
PLOT_NUMBER_RE = re.compile(
    rf"\b(?!Akta|Karta|Strona|Sygnatura|Księga|Ksiega|Teczka|Parafia|Data|Pozycja|Gmina|Metryka)[{UPPER}]\w{{3,}}(?:a|ej|iego|ich|ów|i|y) "
    rf"\d{{1,3}}[a-z]?/\d{{1,3}}\b|\b(?:at|w|na|pod|przy) [{UPPER}]\w+a \d{{1,3}} (?:in|w)\b|"
    rf"\b(?:na|przy) [{UPPER}]\w+ej \d{{1,3}}[a-z]?\b|\b{NAME} \d{{1,3}}, (?:the house|the last house|dom)\b|\b{NAME} \d{{1,4}} (?:koło|k\.|gmina|gm\.|obok)|"
    rf"\b(?:Haus(?:nummer)?\s?Nr\.?|Haus Nr\.|dom(?:u|em)? (?:nr|numer)|ostatni dom\b.{{0,30}}\bnr|maison n°|n° de maison|house no\.?)\s?\d{{1,4}}\b|"
    rf"\b(?:Lipowa|Długa|Polna|Leśna|Ogrodowa|Szkolna|Krótka|Słoneczna|Kwiatowa|Łąkowa|Kościelna|Brzozowa|"
    rf"[{UPPER}]\w+(?:skiego|ckiego|iego|ej|owa|na|ki|ego|uszki)) \d{{1,3}}[a-z]?(?:/\d{{1,3}}| m\. ?\d+)|"
    rf"\b(?:at|w|pod|przy) [{UPPER}]\w+(?:skiego|ckiego|iego|szki|ki|owa|na) \d{{1,3}}\b",
)
AU_POSTCODE_RE = re.compile(r"\b(?:NSW|N\.S\.W\.|VIC|Vic|QLD|Qld|WA|SA|TAS|Tas|ACT|NT)\.?,? (?!1[5-9]\d\d|20[0-3]\d)\d{4}\b")
PL_POSTCODE_RE = re.compile(rf"(?<![\w/.-])\d{{2}}-\d{{3}},?\s+[{UPPER}]\w+")
EU_POSTCODE_RE = re.compile(
    rf"(?:(?:^|[,;(:-]\s*|\b(?:in|à|aus|nach|zu)\s+)\d{{5}}|\b(?:F|D|A|B|CH|L)-\d{{4,5}}|(?:\d[A-Za-z]?|\brue [\w' -]+),? \d{{4}})"
    rf"\s+(?!Mark\b|Franc|Einwohner|Mann\b|Exemplar|Taler|Gulden|Acres|Men\b)[{UPPER}][\wÀ-ÿ-]+|"
    rf"\b[{UPPER}][\wÀ-ÿ-]+ \((?:0[1-9]|[1-9]\d)\d{{3}}\)"
)
AT_HOME_RE = loose(
    r"\b(?:lives? (?:in |just )?at|living at|home (?:is |address )?(?:is |at )|home address|address(?::| is| was)|"
    r"write to (?:her|him|them|me|us)|post to|c/o|zam\.|my addr\w*|(?:her|his|their) (?:home|house|place)|"
    r"assisted living|nursing home|is home to|visitors welcome|chez (?:sa|son|mes|ma|mon|leur|l['’]\w+|(?-i:[A-Z]\w+))|"
    r"można go zastać|"
    r"you(?:['’]ll| will) find (?:him|her|them)|I live|we live|at (?:her|his|their|my|our) home|(?:her|his|their|my) garage|"
    r"zamieszka[łl]\w* (?:obecnie|dziś|w|przy)|"
    r"adresse\s?(?::|est|ist|lautet|actuelle)|anschrift|wohnhaft|domicilié\w*|domicile actuel)\b"
)
FLAT_RE = re.compile(
    r"\b\d{1,6} (?:Highway|Hwy\.?|Route|Rte\.?|County Road|County Rd|Township Road|Range Road|State Route|Rural Route|Concession(?: Road)?) \d+\b|"
    r"\b(?:Trailer|Space|Lot|Suite|Ste) #?\d+, [A-Z]|"
    rf"[,:] (?!Film|Band|Blatt|Folio|Page|Entry|Item|Plot|Grave|Row|Section|Psalm|Regiment|Battalion|Division|Company|Akt|Nr|No|Poz|"
    rf"Karta|Kwatera|Rząd|Grób|Tom|Blok|Block|Reihe|Grab|Feld|Lot|Box|Roll|Reel|Image|Ward|District|Schedule|Hymn|Volume|Vol|Chapter|"
    rf"Tombe|Feuillet|Registre|Register|Urnengrab|Matrikel|Zug|Kompanie|Stalag|Oflag|Compagnie|January|February|March|April|May|June|July|"
    rf"August|September|October|November|December|Januar|Februar|März|Mai|Juni|Juli|Oktober|Dezember|Karton|Signatur|Rep|Tit|Bd|Abt|"
    rf"Fach|Heft|Jg|Bestand|Fol|Bild|Vue|Acte|Cote|Série|Gate|Panel|Tafel|Pier|Bay|Grid|Zone|Bundle|Teczka|Zespół|Sygn|Seria|Skan)"
    rf"[{UPPER}][a-zà-ÿąćęłńśźż]{{2,}}(?:[ -]{NAME})? \d{{1,4}}(?=\.$|$|,| -)"
    r"|"
    r"\b(?:[Ff]lat \d|[Aa]pt\.? #?\d|[Aa]partment \d|[Uu]nit \d|\d(?:st|nd|rd|th)[ -]floor flat|klatka \w+|\d+\. piętro|\w+ piętro|"
    r"interphone|Wohnung \d|\d\. (?:Stock|OG|Etage)|\d(?:er|e|ème) étage|[Aa]ppt\.? \d|bte \d)\b"
    rf"|\b\d{{1,3}}[a-z]? (?:Heol|Stryd|Ffordd|Maes|Bryn|Lôn|Clos|Rhodfa|Tan-y|Min-y|Pen-y|Cwrt|Sráid|Bóthar)\b"
    rf"|\bNo\.? ?\d{{1,3}} {NAME} {NAME},"
    rf"|(?<![\w.,/-])\d{{1,3}}[a-z]? (?!January|February|March|April|May|June|July|August|September|October|November|December|"
    rf"Royal|Regiment|Infantry|Dragoon|Hussar|Field|Battalion|Squadron|Company){NAME}, {NAME}(?:,|\.|$)"
)
LIVES_RE = loose(r"\b(?:habite|habitent|wohnt|wohnen|mieszka|mieszkaja|lives|resides|these days)\b")
STREET_CODES = (
    ADDRESS_EN_RE, ADDRESS_NUMBERED_RE, ADDRESS_LOWER_RE, ADDRESS_FR_RE, ADDRESS_FR_TAIL_RE, ADDRESS_PL_RE,
    ADDRESS_DE_RE, ADDRESS_DE_PREP_RE, ADDRESS_FR_SHORT_RE,
)
POSTCODES = (
    UK_POSTCODE_RE, CITY_CODE_RE, GLUED_POSTCODE_RE, IE_POSTCODE_RE, CA_POSTCODE_RE, US_ZIP_RE, AU_POSTCODE_RE, PL_POSTCODE_RE, EU_POSTCODE_RE,
)
YEAR_BEFORE_RE = re.compile(
    r"\b(?:in|by|since|until|till|about|around|circa|c\.|ca\.?|after|before|during|early|late|and|"
    r"en|vers|depuis|avant|après|dès|de|w|od|do|około|roku|im|seit|um|jahre?|bis|nach|vor|"
    r"january|february|march|april|may|june|july|august|september|october|november|december|spring|summer|"
    r"autumn|winter|married|born|died|baptised|baptized|buried|census)\s*,?\s*$",
    re.I,
)
SENTENCE_BREAK_RE = re.compile(rf"(?<=[.!?])[\"”»)]*\s+(?=[\"„“«(]?[{UPPER}])|\n+")
ABBREVIATION_RE = re.compile(
    rf"(?:\w*(?:[Nn]r|str)|(?<!\d)\d{{1,2}}|\b(?:b|d|c|ca|m|St|Ste|Mr|Mrs|Ms|Dr|Rev|Prof|Sr|Jr|No|Nr|Nos|vol|p|pp|fol|ff|ul|al|pl|os|ur|zm|"
    rf"św|sw|ks|śp|sp|geb|gest|verst|verh|Str|Tel|tel|tél|Tél|kom|bd|av|Bd|Av|Mme|M|Mlle|Hr|Fr|Frl|ob|m|lok|woj|"
    rf"pow|gm|ref|ed|sygn|zam|dow|N|Co|(?<!\d\d\d\d )r|arr|dep|[{UPPER}]))\.$"
)

###############
# First names
###############


def folded(word: str) -> str:
    """Lower case without accents, so Małgorzata and Malgorzata compare equal."""
    plain = unicodedata.normalize("NFKD", word.casefold().replace("ł", "l"))
    return "".join(mark for mark in plain if not unicodedata.combining(mark))


def polish_forms(name: str) -> set[str]:
    """The name with its usual Polish case endings, folded."""
    if name.endswith("a"):
        stem = name[:-1]
        soft = {"k": "ce", "g": "dze", "r": "rze", "t": "cie", "d": "dzie"}.get(stem[-1])
        return {name, *(stem + end for end in ("i", "y", "e", "o", "ie")), *({stem[:-1] + soft} if soft else ())}
    if name[-1] in "yi":
        return {name, name + "ego", name + "emu", name + "m"}
    stem = {"ek": name[:-2] + "k", "el": name[:-2] + "l", "er": name[:-2] + "r"}.get(name[-2:], name)
    return {name, *(stem + end for end in ("a", "owi", "em", "iem", "ie", "u"))}


GIVEN_NAMES = frozenset(GIVEN_WESTERN.split()) | frozenset(
    form for name in GIVEN_POLISH.split() for form in polish_forms(name)
)

###############
# Text helpers
###############


LOOKALIKES = str.maketrans("аеорсухіѕкмтнвАЕОРСХІКМТНВ", "aeopcyxiskmthbAEOPCXIKMTHB")
MIXED_WORD_RE = re.compile(r"(?=\w*[a-zA-Z])(?=\w*[а-яА-Яіѕ])\w+")


def normalize(text: str) -> str:
    """Undo entities, look-alike characters, invisible characters and odd spacing."""
    plain = unicodedata.normalize("NFKC", html.unescape(text).replace("\N{CIRCLED LATIN SMALL LETTER A}", "@"))
    plain = MIXED_WORD_RE.sub(lambda word: word.group().translate(LOOKALIKES), plain)
    visible = "".join(mark for mark in plain if unicodedata.category(mark) != "Cf")
    return re.sub(r"[^\S\n]+", " ", re.sub(r"[‐-―−]", "-", visible))


def sentences(text: str) -> list[str]:
    """Split into sentences, keeping common abbreviations and initials joined."""
    parts: list[str] = []
    for part in SENTENCE_BREAK_RE.split(text):
        if parts and ABBREVIATION_RE.search(parts[-1]):
            parts = [*parts[:-1], f"{parts[-1]} {part}"]
        elif part.strip():
            parts = [*parts, part]
    return parts


def years(text: str) -> list[int]:
    """Every plausible calendar year written in the text."""
    return [int(match.group()) for match in YEAR_RE.finditer(text)]


def pesel(digits: str) -> bool:
    """True when eleven digits form a valid Polish PESEL."""
    weights = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3, 1)
    month, day = int(digits[2:4]) % 20, int(digits[4:6])
    checked = sum(int(mark) * weight for mark, weight in zip(digits, weights)) % 10 == 0
    return checked and 1 <= month <= 12 and 1 <= day <= 31


def tax_id(digits: str) -> bool:
    """True when eleven digits form a valid German tax ID (ISO 7064 mod 11,10)."""
    product = 10
    for mark in digits[:10]:
        total = (int(mark) + product) % 10 or 10
        product = total * 2 % 11
    return digits[0] != "0" and (11 - product) % 10 == int(digits[10])


def iban(token: str) -> bool:
    """True when the token passes the IBAN mod 97 check, with or without a Polish country code."""
    compact = re.sub(r"\W", "", token).upper()
    full = f"PL{compact}" if re.fullmatch(r"\d{26}", compact) else compact
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", full):
        return False
    return int("".join(str(int(mark, 36)) for mark in full[4:] + full[:4])) % 97 == 1


def is_street_number(match: re.Match[str]) -> bool:
    """False when the leading number is a year introduced as one."""
    if not re.fullmatch(YEAR, match.group("number")):
        return True
    return match.start("number") > 0 and not YEAR_BEFORE_RE.search(match.string[: match.start("number")])


def dates_in(sentence: str) -> list[int]:
    """Years in the sentence, leaving out house numbers that look like years."""
    houses = {
        match.start("number") for rule in STREET_CODES for match in rule.finditer(sentence) if is_street_number(match)
    }
    era = [1900] if OLD_ERA_RE.search(sentence) else []
    return [int(match.group()) for match in YEAR_RE.finditer(sentence) if match.start() not in houses] + era


###############
# Contact details
###############


def has_email(text: str) -> bool:
    """True for a mailbox, a disguised mailbox, a social handle or a username."""
    unquoted = re.sub(rf"[\"'“”„«»‘’]\s?({AT_WORD}|{DOT_WORD})\s?[\"'“”„«»‘’]", r"\1", text, flags=re.I)
    joined = SPACED_RE.sub(lambda run: run.group().replace(" ", ""), unquoted)
    no_links = URL_RE.sub(" ", joined)
    anywhere = (MAIL_HOST_RE, WORDED_MAIL_RE, HANDLE_MAIL_RE, USERNAME_RE, GLUED_MAIL_RE, AT_NAMED_RE, PROFILE_RE, SHOUTED_AT_RE)
    if any(rule.search(joined) for rule in anywhere):
        return True
    if AT_SIGN_RE.search(no_links) or WRAPPED_AT_RE.search(no_links) or HANDLE_RE.search(no_links):
        return True
    return any(
        SOCIAL_RE.search(sentence)
        and not (SHARED_PAGE_RE.search(sentence) and not KIN_RE.search(sentence) and not people_in(sentence))
        for sentence in sentences(joined)
    )


def is_phone(run: str, before: str, after: str) -> bool:
    """Decide whether one run of digits is a phone number from its shape and its neighbours."""
    digits = re.sub(r"\D", "", run)
    groups = [len(group) for group in re.findall(r"\d+", run)]
    ahead = after if len(after) <= 28 else re.sub(r"\S*$", "", after[:28])
    behind = before if len(before) <= 50 else re.sub(r"^\S*", "", before[-50:])
    labelled = bool(PHONE_LABEL_RE.search(behind) or PHONE_LABEL_RE.search(ahead))
    if labelled and len(digits) >= 6 and not YEAR_RE.search(run):
        return True
    if REFERENCE_RE.search(before[-30:]) or UNIT_AFTER_RE.match(after):
        return False
    if run.lstrip("( ").startswith("+") or (digits.startswith("00") and len(digits) >= 10):
        return len(digits) >= 8
    if digits.startswith("0"):
        return 9 <= len(digits) <= 12
    if len(digits) in {10, 11} and re.fullmatch(r"1?[2-9]\d{2}[2-9]\d{6}", digits):
        return groups in ([10], [11], [3, 3, 4], [1, 3, 3, 4], [3, 7], [1, 10])
    if re.fullmatch(r"[2-9]\d{2}-\d{4}", run.strip()) and not re.fullmatch(YEAR, digits[3:]):
        return True
    if len(digits) != 9:
        return False
    polish_mobile = digits[:2] in {"45", "50", "51", "53", "57", "60", "66", "69", "72", "73", "78", "79", "88"}
    return (digits[0] in "2345678" and groups in ([3, 3, 3], [2, 3, 2, 2])) or (polish_mobile and groups in ([3, 6], [9], [3, 2, 2, 2]))


def has_phone(text: str) -> bool:
    """True when any digit run, or a number spelled out in words, reads as a phone number."""
    plain = URL_RE.sub(" ", text)
    if SPOKEN_DIGITS_RE.search(plain) or re.search(r"\btel:\s?\+?\d", text, re.I):
        return True
    return any(
        is_phone(match.group(), version[: match.start()], version[match.end():])
        for version in (plain, re.sub(r"\s/\s", " | ", plain))
        for match in DIGIT_RUN_RE.finditer(version)
    )


def of_institution(sentence: str, start: int) -> bool:
    """True when the address at start belongs to an archive, church or office named just before it."""
    before = unaccent(sentence[max(0, start - 45): start])
    found = [match.end() for match in INSTITUTION_RE.finditer(before)]
    return bool(found) and not people_in(before[found[-1]:]) and not KIN_RE.search(before[found[-1]:])


def has_address(text: str, today: int, living: bool) -> bool:
    """True for a street address or a modern postcode that is not dated history."""
    joined = re.sub(r"\s*\n\s*", ", ", text)
    everything = dates_in(joined)
    context: list[int] = []
    for sentence in sentences(joined):
        here = dates_in(sentence)
        plain = unaccent(sentence)
        context = here or context or everything
        someone = bool(KIN_RE.search(plain) or people_in(plain) or re.search(r"\b(?:him|her|them|my|our)\b", plain))
        personal = bool(DESCENDANT_RE.search(plain)) or (bool(LIVES_RE.search(plain)) and not here) or (
            someone and bool(PRESENT_LIFE_RE.search(plain) or NOW_RE.search(plain))
            and not (here and max(here) < today - ADULT_EVENT_YEARS and not NOW_RE.search(plain))
        )
        dated = here if living or AT_HOME_RE.search(plain) else context
        history = not personal and bool(dated) and min(dated) <= today - OLD_RECORD_YEARS
        codes = [
            match.start() for rule in POSTCODES for match in rule.finditer(sentence)
            if not REFERENCE_RE.search(sentence[: match.start()][-30:])
        ]
        streets = [match.start() for rule in (PO_BOX_RE, PLOT_NUMBER_RE, HOUSE_LINE_RE, FLAT_RE) for match in rule.finditer(sentence)] + [
            match.start() for rule in STREET_CODES for match in rule.finditer(sentence) if is_street_number(match)
        ]
        at_home = AT_HOME_RE.search(plain) and re.search(r"\d", YEAR_RE.sub(" ", sentence))
        if any(not of_institution(sentence, start) or personal for start in codes):
            return True
        if not history and any(not of_institution(sentence, start) or personal for start in streets):
            return True
        if at_home and not history:
            return True
    return False


def is_id_token(token: str) -> bool:
    """True for a long digit string or a mixed code of the kind printed on cards."""
    digits = len(re.sub(r"\D", "", token))
    mixed = re.fullmatch(r"[A-Z0-9]{7,}", token) and re.search(r"[A-Z]", token) and digits >= 1
    return bool(mixed) or (digits >= 5 and not LIFE_SPAN_RE.fullmatch(token) and not re.fullmatch(r"\d{1,2}[./]\d{1,2}[./]\d{4}", token))


def has_id_number(text: str, today: int) -> bool:
    """True for a labelled or checksum-valid identity, tax, health, document or bank number."""
    plain = URL_RE.sub(" ", text)
    for match in re.finditer(r"(?<![\w.,/-])\d(?:[ .]?\d){10}(?![\w/])", plain):
        digits = re.sub(r"\D", "", match.group())
        if not REFERENCE_RE.search(plain[: match.start()][-30:]) and (pesel(digits) or tax_id(digits)):
            return True
    if any(iban(match.group()) for match in re.finditer(r"(?<!\w)\d{2}(?: ?\d{4}){6}(?!\w)", plain)):
        return True
    if any(
        not re.match(r"[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3}", match.group()) or iban(match.group())
        for match in SHAPED_ID_RE.finditer(plain)
    ):
        return True
    if any(
        len(re.findall(r"[A-Z]+|\d+", match.group())) >= 4 and re.search(r"\d", match.group())
        for match in re.finditer(r"(?<![\w/.-])[A-Z0-9]{8,12}(?![\w/-])", plain)
    ):
        return True
    for sentence in sentences(plain):
        folded_sentence = unaccent(sentence)
        old = any(year <= today - OLD_RECORD_YEARS for year in dates_in(sentence))
        if old or DEATH_RE.search(folded_sentence) or not (people_in(folded_sentence) or KIN_RE.search(folded_sentence)):
            continue
        for token in ID_TOKEN_RE.finditer(sentence):
            digits = len(re.sub(r"\D", "", token.group()))
            if digits >= 7 and not REFERENCE_RE.search(sentence[: token.start()][-30:]) and not years(token.group()):
                return True
    for rule in (MODERN_ID_RE, OLD_ID_RE):
        for label in rule.finditer(plain):
            window = plain[max(0, label.start() - 45): label.end() + 80]
            dated = [year for year in years(window[: 45 + len(label.group()) + (45 if rule is OLD_ID_RE else 80)]) if year <= today - OLD_RECORD_YEARS]
            if dated and (rule is OLD_ID_RE or OLD_ACCOUNT_RE.search(label.group())):
                continue
            tokens = [token.group() for token in ID_TOKEN_RE.finditer(window)]
            if any(is_id_token(part) for token in tokens for part in (token, *token.split())):
                return True
    return False


###############
# Living people
###############

Deaths = tuple[tuple[str, int | None], ...]


def people_in(sentence: str) -> list[tuple[int, int]]:
    """Where the sentence names a person by first name or by title and surname."""
    spans = [match.span() for match in HONORIFIC_RE.finditer(sentence)]
    for match in re.finditer(rf"[{UPPER}][\wÀ-ÿ]+(?:-{NAME})?", sentence):
        word = folded(re.split(r"-", match.group())[0])
        known = word in GIVEN_NAMES or (word.endswith("s") and word[:-1] in GIVEN_NAMES)
        rest = sentence[match.end():]
        if not known or any(start <= match.start() < end for start, end in spans):
            continue
        lead = sentence[: match.start()]
        if SAINT_RE.search(lead) or TITLE_OR_STREET_RE.search(lead) or PLACE_AFTER_RE.match(rest):
            continue
        verb = re.match(r"\s+(?:is|has|was|says|and|who|still|will)\b", rest) and word not in {"may", "april", "june", "august", "will"}
        surname = re.match(rf"(?:\s+(?:[{UPPER}]\.|de|du|von|van|z domu|née|{NAME}))*\s+{NAME}", rest)
        if word in GIVEN_AMBIGUOUS and not surname and not verb and not KIN_RE.search(sentence[max(0, match.start() - 14): match.start()]):
            continue
        spans.append((match.start(), match.end() + (surname.end() if surname else 0)))
    spans.extend(
        match.span(1) for match in KIN_NAME_RE.finditer(sentence)
        if not PLACE_NAME_RE.search(match.group(1)) and not any(start <= match.start(1) < end for start, end in spans)
    )
    return spans


def is_deceased(fragment: str, year: int | None, deceased: Deaths) -> bool:
    """True when the fragment names someone the tree already proves dead by that year."""
    words = {folded(word) for word in re.findall(rf"{WORD}+", re.sub(r"['’]s\b", "", fragment))}
    return any(
        folded(name.split()[0]) in words and (year is None or died is None or year <= died)
        for name, died in deceased
        if name.split()
    )


def death_follows(rest: str) -> bool:
    """True when the text after a person states their death before moving to someone else."""
    rest = re.sub(rf"^(?:\s{NAME})*(?:,| and| et| und| i| &)\s{NAME}", "", rest)
    death = DEATH_RE.search(rest)
    span = LIFE_SPAN_RE.search(rest[:60])
    if span and not KIN_RE.search(rest[: span.start()]):
        return True
    if not death:
        return False
    between = rest[: death.start()]
    if KILLED_OTHER_RE.match(rest[death.start():]):
        return False
    if OTHERS_DEATH_RE.search(rest[: death.start()]) or OTHERS_DEATH_RE.search(rest[: death.end()] + " "):
        return False
    return not KIN_RE.search(between) and not re.search(r";(?!\s*$)", between) and not re.search(rf"\band {NAME}", between)


def born_long_ago(sentence: str, end: int, today: int) -> bool:
    """True when an old birth year, or an age in an old year, follows the person."""
    rest = sentence[end: end + 70].split(";")[0]
    birth = BIRTH_RE.search(rest)
    if birth and int(birth.group("year")) < today - LIFESPAN_YEARS:
        return True
    age = AGE_RE.search(rest)
    here = dates_in(sentence[max(0, end + age.start() - 60): end + age.end() + 40]) if age else []
    return bool(age and here) and min(here) - int(age.group(1)) < today - LIFESPAN_YEARS and max(here) < today - 60


def death_states(sentence: str, start: int, end: int, following: str, today: int) -> bool:
    """True when a death is stated for the person mentioned at start to end."""
    before = sentence[max(0, start - 45): start]
    if DEATH_BEFORE_RE.search(before):
        return True
    if death_follows(sentence[end:]) or born_long_ago(sentence, end, today):
        return True
    later = re.finditer(
        r"(?:^|[.!?] )\s*(?:he|she|they|both|all|on|ona|oni|oboje|zmarl\w*|il|elle|ils|er|sie|beide)\b[^.!?]{0,80}",
        following[:320],
        re.I,
    )
    if re.match(r"\s*(?:todes\w+|died|death|killed|gest\.|zm\.|mort|deces|(?:dort|hier|da) (?:ver)?starb (?:er|sie)|(?:il|elle) y (?:meurt|mourut))\b", following, re.I):
        return True
    return any(DEATH_RE.search(opening.group() + ".") for opening in later)


def recent_years(sentence: str, floor: int) -> list[int]:
    """Years at or after the floor, leaving out life spans, stated deaths and an archive's own work."""
    bare = LIFE_SPAN_RE.sub(" ", sentence)
    bare = DEATH_YEAR_RE.sub(" ", bare)
    if (ARCHIVE_WORK_RE.search(bare) or KEEPER_RE.search(bare)) and not DESCENDANT_RE.search(bare):
        return []
    return [year for year in dates_in(bare) if floor <= year <= floor + ADULT_EVENT_YEARS + 1]


def is_young(sentence: str, end: int, today: int) -> bool:
    """True when an age beside the person and a year put their birth inside the lifespan limit."""
    rest = sentence[end: end + 40]
    age = re.match(r"\W{1,3}(?:then )?(?:aged? |at )?(\d{1,2})(?: (months?|weeks?|days?))?\b(?![./-]\d|\.? [A-Z]|\.? de )", rest)
    here = [year for year in dates_in(sentence) if year <= today]
    if not age or not here:
        return False
    return min(here) - (0 if age.group(2) else int(age.group(1))) >= today - LIFESPAN_YEARS


def births_open(sentence: str, previous: str, following: str, today: int, deceased: Deaths) -> bool:
    """True when someone born inside the lifespan limit has no stated death."""
    for rule in (BIRTH_RE, OPEN_SPAN_RE, BRACKET_YEAR_RE):
        for match in rule.finditer(sentence):
            before = sentence[: match.start()]
            nobody_new = not KIN_RE.search(before) and not people_in(before)
            if int(match.group("year")) < today - LIFESPAN_YEARS:
                continue
            if rule is BRACKET_YEAR_RE and not KIN_RE.search(sentence):
                continue
            if death_states(sentence, match.start(), match.end(), following, today):
                continue
            if re.match(r"\s*;?\s*(?:d\.|died|zm\.|gest\.|†)", sentence[match.end():], re.I):
                continue
            if DEATH_RE.search(before) and not KIN_RE.search(before[DEATH_RE.search(before).start():]):
                continue
            if nobody_new and DEATH_RE.search(previous):
                continue
            if not is_deceased(before[-60:], None, deceased):
                return True
    return False


def sentence_reasons(
    sentence: str, previous: str, following: str, context: list[int], everything: list[int], dateless: bool, settled: bool, recent_context: bool,
    today: int, deceased: Deaths,
) -> set[str]:
    """Names of the rules that find a possibly living person in one sentence."""
    floor = today - ADULT_EVENT_YEARS
    here = dates_in(DEATH_YEAR_RE.sub(" ", LIFE_SPAN_RE.sub(" ", sentence)))
    here = here or (context if RELATIVE_DATE_RE.search(sentence) else [])
    recent = recent_years(sentence, floor)
    dated_old = bool(here) and max(here) < floor
    old = bool(context) and max(context) < floor
    now = bool(NOW_RE.search(sentence))
    asof = min(recent) if recent else None

    def is_open(span: tuple[int, int], width: int) -> bool:
        return not death_states(sentence, *span, following, today) and not is_deceased(
            sentence[span[0]: span[1] + width], asof, deceased
        )

    kin = [match for match in KIN_RE.finditer(sentence) if is_open(match.span(), 40)]
    people = [span for span in people_in(sentence) if is_open(span, 0)]
    full_names = [
        (match.start(), match.group()) for match in re.finditer(FULL_NAME, sentence)
        if not INSTITUTION_RE.search(match.group()) and not PLACE_NAME_RE.search(match.group()) and is_open(match.span(), 0)
    ]
    named = [start for start, _ in full_names]
    close_kin = [match for match in kin if not PARENT_RE.match(match.group())]
    present = bool(PRESENT_LIFE_RE.search(sentence) or PRESENT_VERB_RE.search(sentence))

    after = [re.sub(r"^ \([^)]*\)", "", sentence[end:]) for _, end in people]
    acting = any(
        PERSON_VERB_RE.match(rest) or MODERN_AUX_RE.match(rest)
        or (not (old and settled) and (PRESENT_AUX_RE.match(rest) or APPOSITION_RE.match(rest)))
        for rest in after
    )
    full_acting = any(re.match(r" (?:is|are) \w+ing\b", sentence[start:][len(name):]) for start, name in full_names)

    def near(match: re.Match[str], before: int, after: int) -> bool:
        low, high = match.start() - before, match.end() + after
        starts = [*(start for start, _ in people), *(item.start() for item in close_kin)]
        return any(low <= start <= high for start in starts)

    found = {
        "birth": births_open(sentence, previous, following, today, deceased),
        "present": present and (
            (bool(kin or people) and not dated_old) or (bool(PERSON_RE.search(sentence)) and (not old or now)) or (bool(kin or people) and now)
        ),
        "acting": (acting or full_acting) and not dated_old,
        "object": bool(OBJECT_RE.search(sentence)) and bool(people or named),
        "at-place": bool(AT_PLACE_RE.search(sentence)) and bool(STANDS_RE.search(sentence)) and bool(people or named),
        "age": bool(AGE_BRACKET_RE.search(sentence)) and not DEATH_RE.search(sentence) and not dated_old and not (old and settled),
        "parent-of": not everything and any(
            is_open((match.end(), match.end()), 40) for match in PARENT_OF_RE.finditer(sentence)
        ),
        "forebear-named": not dated_old and any(
            any(start < match.start() for start, _ in people) for match in GREAT_FOREBEAR_RE.finditer(sentence)
        ),
        "great": any(is_open(match.span(), 40) for match in GREAT_DESCENDANT_RE.finditer(sentence)),
        "source": bool(re.match(r"(?:wedlug|selon|according to|laut|d['’]apres|nach)\b", sentence, re.I)) and bool(people)
        and bool(DESCENDANT_RE.search(sentence)),
        "home": bool(HOME_VERB_RE.search(sentence)) and bool(people or named) and not here,
        "now": now and not dated_old and bool(people),
        "recently": bool(RECENTLY_RE.search(sentence)) and not dated_old
        and bool(people or named or kin or re.search(r"\b(?:he|she|they|il|elle|er|sie|ona)\b", sentence, re.I)),
        "home-kin": not dated_old and any(is_open(match.span(), 0) for match in HOME_KIN_RE.finditer(sentence)),
        "young": any(is_open(span, 0) and is_young(sentence, span[1], today) for span in people_in(sentence)),
        "clause": bool(LIVING_CLAUSE_RE.search(sentence)) and bool(people or named),
        "photo-credit": bool(PHOTO_CREDIT_RE.search(sentence)) and bool(people or named) and not dated_old,
        "recent": bool(recent) and bool(people or close_kin or (named and max(recent) > today - 30)),
        "recent-before": recent_context and not here and (
            bool(people) or bool(re.match(FULL_NAME, sentence)) and bool(named)
        ),
        "descendant": (not dated_old or now or present) and any(
            is_open(match.span(), 40) and sentence[match.end(): match.end() + 1] not in {"'", "’"}
            and not (re.search(r"\b(?:was|were) (?:an? |the )?$", sentence[: match.start()], re.I) and re.match(r" of\b", sentence[match.end():]))
            and not re.match(r" (?:des|du|la|les)\b", sentence[match.end():])
            and not (re.match(r" of\b", sentence[match.end():]) and DEATH_RE.search(sentence[: match.start()]))
            and not (
                re.fullmatch(r"descend[ae]nts?", match.group(), re.I) and re.match(r" of\b", sentence[match.end():])
                and not any(end <= match.start() for _, end in people)
            )
            for match in DESCENDANT_RE.finditer(sentence)
        ),
        "forebear": any(
            not years(re.split(r"[;.]", sentence[match.end():])[0]) and is_open(match.span(), 40)
            for match in FOREBEAR_OF_RE.finditer(sentence)
        ),
        "role": bool(PRESENT_ROLE_RE.search(sentence)) and not dated_old,
        "survivor": bool(SURVIVOR_RE.search(sentence)) and not old and bool(kin or people),
        "own": any(
            is_open(match.span(), 0) and not (OLD_KIN_RE.search(match.group()) and not recent)
            and not (COLLECTIVE_RE.search(match.group()) and not re.match(rf",? {NAME}", sentence[match.end():]))
            for match in OWN_KIN_RE.finditer(sentence)
        ),
        "credit": not dated_old and (not old or present or now) and any(
            near(match, 40, 70) for match in CREDIT_RE.finditer(sentence)
        ),
        "aside": not dated_old and (bool(FIRST_HAND_RE.search(sentence)) or any(
            near(match, 30, 50) or any(match.start() - 30 <= start <= match.end() + 50 for start in named)
            for match in ASIDE_RE.finditer(sentence)
        )),
        "dna": bool(DNA_RE.search(sentence)),
        "short-birth": bool(SHORT_BIRTH_RE.search(sentence)) and not dated_old,
        "living": bool(LIVING_WORD_RE.search(sentence)),
        "undated": dateless and (not (previous or following) or bool(KIN_NAME_RE.search(sentence))) and len(sentence) <= 170
        and not re.search(r"\d|\b(?:was|were|had|war|waren|hatte|wurde|kam|fut|etait|avait|byl\w?)\b|(?:[,;].*){4}", sentence) and any(
            not RELATION_OF_RE.search(sentence[: start]) for start, _ in people
        ),
    }
    return {name for name, hit in found.items() if hit}


def living_reasons(text: str, today: int, deceased: Deaths) -> set[str]:
    """Names of every rule that finds a possibly living person anywhere in the text."""
    parts = sentences(unaccent(text))
    dated = [dates_in(LIFE_SPAN_RE.sub(" ", part)) for part in parts]
    recents = [bool(recent_years(part, today - ADULT_EVENT_YEARS)) for part in parts]
    everything = [year for group in dated for year in group]
    reasons: set[str] = set()
    for index, sentence in enumerate(parts):
        latest = next((group for group in reversed(dated[: index + 1]) if group), everything)
        reasons = reasons | sentence_reasons(
            sentence, parts[index - 1] if index else "", " ".join(parts[index + 1:]), latest, everything, not any(years(part) for part in parts), any(dated[: index + 1]),
            index > 0 and recents[index - 1], today, deceased,
        )
    return reasons


###############
# Names to confirm
###############

OPENING_WORD = (
    r"Im|Am|Das|Die|Der|Den|Dem|Des|Ein|Eine|Einer|Als|Wie|Und|Le|La|Les|Un|Une|Des|Et|Na|We|Po|Od|Do|"
    r"An|Then|When|Till|Until|His|Her|Their|Its|This|That|These|Our|My|He|She|They|It|Is|Was|As|If|Now|Mother|Father|Born|Married|Parents"
)
CAPITAL_RUN_RE = re.compile(
    rf"(?<![\w'’-])(?!(?:{OPENING_WORD})\b)(?:{NAME}|[{UPPER}]\.)"
    rf"(?:[ -](?:[{UPPER}]\.|de|du|la|le|von|van|der|den|zu|z domu|{NAME}))*[ -]{NAME}"
)
RECORD_WORD_RE = re.compile(
    r"\b(?:Index|Enumeration|Baptisms?|Marriages?|Burials?|Births?|Deaths?|Papers|Collection|Group|Service|Monument|National|"
    r"Notices|Parish|Record|Records|Office|Volume|History|Historical|Project|Library|Department|Civil)\b"
)
TITLES = frozenset(
    "mr mrs ms miss mme mlle dr herr herrn frau pan pani pana pania panem sir lady rev private sergeant captain".split()
)


def is_proven_dead(name: str, before: str, deceased: Deaths) -> bool:
    """True when the name fits one person the tree proves dead; a surname alone or a grandchild never does."""
    parts = {folded(word) for word in re.findall(rf"[{UPPER}]{WORD}+", re.sub(r"['’]s\b", "", name))} - TITLES
    if DESCENDANT_RE.search(before[-30:]):
        return False
    for known, _ in deceased:
        forms = [polish_forms(folded(word)) for word in known.split() if len(word) > 2]
        if forms and parts & forms[0] and parts <= set().union(*forms):
            return True
    return False


def named_people(text: str, *, deceased: Deaths = (), places: str = "") -> list[tuple[str, str]]:
    """Each person named whom the tree does not prove dead, with the sentence; places lists known place names."""
    named: list[tuple[str, str]] = []
    for sentence in sentences(normalize(text)):
        bare = unaccent(sentence)
        shown = sentence if len(bare) == len(sentence) else bare
        known = people_in(bare)
        runs = [
            match.span() for match in CAPITAL_RUN_RE.finditer(bare)
            if not PLACE_NAME_RE.search(match.group()) and not INSTITUTION_RE.search(match.group())
            and not RECORD_WORD_RE.search(match.group()) and not re.search(r"\d", match.group()) and match.group() not in places
            and not any(start < match.end() and match.start() < end for start, end in known)
        ]
        for start, end in sorted([*known, *runs]):
            if not is_proven_dead(shown[start:end], bare[:start], deceased):
                named.append((shown[start:end], shown.strip()))
    return named


###############
# Contact details to confirm
###############

NOT_A_STREET = (
    r"Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|January|February|March|April|June|July|August|September|October|"
    r"November|December|Januar|Februar|März|Mai|Juni|Juli|Oktober|Dezember|"
    r"Aged?|In|On|By|At|From|To|Nos?|Nr|Of|And|The|Between|Until|After|Before|About|Item|Entry|Line|Page|Chapter|Volume|Vol|Folio|Psalm\w*|"
    r"Note|Year|Class|Company|Regiment|Infantry|Lot|Section|Block|Ward|District|Film|Image|Box|Roll|"
    r"Am|Im|Vom|Zum|Mit|Um|Bis|Anno|Erst|Etwa|Alter|Zeile|Eintrag|Taufbuch|Band|Bild|Blatt|Seite|Karton|Ausgabe|Lager|Abteilung|Heft|"
    r"Eheschlie(?:ß|ss)ung|Vermögen|Schulden|\w*[Nn]ummer|Le|Les|Vers|Acte|Page|Feuillet|Vue|Tome|"
    r"W|Do|Od|Około|Rękopis|Strona|Akt|Zeszyt|Tom|Karta"
)
STREET_WORD = r"rue|avenue|boulevard|place|allée|chemin|quai|impasse|route|cours|passage|ul\.|al\.|pl\.|os\."
SHORT_HOST = r"wp|o2|op|onet\w*|interi\w*|gmail\w*|tlen\w*|sfr|free|orange|neuf|freenet|voo"
LONG_NUMBER_RE = re.compile(
    r"(?<![\w,£$€/])(?:[A-Z]{1,5}[ .-]?)?\+?\(?\d(?:[ .\-/()]{0,3}\d){5,}(?:[ -]?[A-Z]{1,2}\b(?!/))?(?!\w)"
)
CARD_CODE_RE = re.compile(r"(?<![\w/])(?=[A-Z]*\d)(?=\d*[A-Z])(?=(?:[A-Z]*\d){3})[A-Z0-9]{6,}(?!\w)|\bID [A-Z0-9]{7,}\b")
USERNAME_LIKE_RE = re.compile(
    r"(?<![\w/.])[a-z][\w.-]*[a-z][\w.-]*\d\w*|(?<!\w)@\w[\w.]+|\w{3,}#\d{4}\b|"
    r"(?<![\w@.])[a-z][\w-]*[._][a-z][\w-]*[a-z](?=\s)"
)
SITE_RE = re.compile(rf"(?<![\w.])(?:https?://)?[\w-]+(?:\.[\w-]+)*\.(?:{TLD})\b(?:/\S*)?", re.I)
SPOKEN_MAIL_RE = re.compile(
    rf"(?<!\w)[\w.-]{{5,}} (?:arrobase|arobase|małpa|malpa|klammeraffe|ät) [\w-]+|"
    rf"(?<!\w)(?-i:[a-z0-9])[\w.-]{{5,}} (?:at|chez|na) (?:{MAIL_HOSTS}|{SHORT_HOST})(?!\w)", re.I
)
APP_RE = re.compile(r"\b(?:Discord|Messenger|[Tt]hreema|[Ss]napchat|[Ss]kype|[Ww]hats\s?[Aa]pp|[Ii]nstagram|[Ff]acebook|[Tt]ik[Tt]ok|[Vv]iber)\b")
HOUSE_NUMBER_RE = re.compile(
    rf"(?<![\w/.,£$€-])(?!{YEAR}\b)\d{{1,5}}(?:/\d{{1,4}})?[a-zA-Z]?(?: bis| ter)?(?:"
    rf",? (?:{STREET_WORD}) (?:d[eu]s? (?:la )?|la |d['’]|l['’])*{NAME}| The {NAME}| {NAME} {NAME}(?: {NAME})*| {NAME}-{WORD}+)|"
    rf"(?<![\w-])(?!(?:{NOT_A_STREET})\b){NAME}(?: {NAME})* (?!{YEAR}\b)\d{{1,4}}(?:/\d{{1,4}})?[a-zA-Z]?\b(?![.,]\d|[/-]\d|\. [{UPPER}]\w+ \d{{4}})"
)
DATED_ONLY_RE = re.compile(rf"^\d{{1,3}} \({YEAR}$|\d{{1,2}}[./ -]{{1,2}}\d{{1,2}}[./ -]{{1,2}}\d{{2,4}}(?!\d)|{YEAR}(?!\d)|\W")


def is_house_number(phrase: str, before: str) -> bool:
    """False when the number counts pages, entries or units instead of naming a house."""
    page = REFERENCE_RE.search(before[-30:]) and not re.search(r"\b[Nn][or]\.? ?$", before)
    return not page and not RECORD_WORD_RE.search(phrase)


def is_history(sentence: str, today: int) -> bool:
    """True when every year is old and nothing speaks of today; digits inside a longer number are not years."""
    bare = LONG_NUMBER_RE.sub(lambda run: " " if DATED_ONLY_RE.sub("", run.group()) else run.group(), sentence)
    here, plain = dates_in(bare), unaccent(sentence)
    current = NOW_RE.search(plain) or DESCENDANT_RE.search(plain) or LIVES_RE.search(plain)
    return bool(here) and max(here) <= today - OLD_RECORD_YEARS and not current


def contact_details(text: str, *, today: int) -> list[tuple[str, str]]:
    """Each handle, postcode, long number and address-like phrase, with its sentence; old sentences keep the first two."""
    found: list[tuple[str, str]] = []
    always = (SITE_RE, SPOKEN_MAIL_RE, USERNAME_LIKE_RE, APP_RE, *POSTCODES)
    streets = (HOUSE_NUMBER_RE, *STREET_CODES, PO_BOX_RE, FLAT_RE)
    for sentence in sentences(normalize(text)):
        spans: list[tuple[int, int]] = []
        for rule in always if is_history(sentence, today) else (*always, LONG_NUMBER_RE, CARD_CODE_RE, *streets):
            for match in rule.finditer(sentence):
                taken = any(start < match.end() and match.start() < end for start, end in spans)
                place = rule not in {*POSTCODES, *streets} or is_house_number(match.group(), sentence[: match.start()])
                if place and not taken and DATED_ONLY_RE.sub("", match.group()):
                    spans.append(match.span())
        found.extend((sentence[start:end].strip(" ,"), sentence.strip()) for start, end in sorted(spans))
    return found


###############
# Entry point
###############


@functools.lru_cache(maxsize=4096)
def text_findings(
    text: str,
    *,
    today: int,
    narrative: bool = True,
    deceased: Deaths = (),
) -> list[tuple[str, str]]:
    """Issue codes and messages for one string; living-person rules run on narrative text only."""
    plain = normalize(text)
    living = bool(living_reasons(plain, today, deceased))
    found = {
        "PRIVACY_EMAIL": has_email(plain),
        "PRIVACY_PHONE": has_phone(plain),
        "PRIVACY_STREET_ADDRESS": has_address(plain, today, living),
        "PRIVACY_ID_NUMBER": has_id_number(plain, today),
        "PRIVACY_LIVING_PERSON": narrative and living,
    }
    return [(code, MESSAGES[code]) for code, hit in found.items() if hit]
