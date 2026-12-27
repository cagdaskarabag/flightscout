"""Offline city-name to airport IATA lookup (zero API keys, zero network calls).

Supports English, Turkish, and Czech spellings plus diacritic-insensitive matching
so non-technical users can type "Punta Cana", "Prague", "Istanbul", "Roma", or "PUJ".
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

IATA_RE = re.compile(r"^[A-Z]{3}$")
PAREN_IATA_RE = re.compile(r"\(([A-Z]{3})\)")
PREFIX_IATA_RE = re.compile(r"^([A-Z]{3})\s*[—–\-:|]")


@dataclass(frozen=True)
class AirportEntry:
    iata: str
    city: str
    airport_name: str
    country: str
    aliases: tuple[str, ...] = ()
    primary: bool = True

    def to_dict(self) -> dict[str, str]:
        return {
            "iata": self.iata,
            "city": self.city,
            "airport_name": self.airport_name,
            "country": self.country,
            "label": f"{self.iata} — {self.city}, {self.country} ({self.airport_name})",
        }


# Curated global & holiday destination table (180+ airports, ordered with primary city hubs first)
AIRPORTS: tuple[AirportEntry, ...] = (
    # Czechia & Central Europe
    AirportEntry("PRG", "Prague", "Václav Havel Airport", "Czechia", ("praha", "prag", "vaclav havel", "ruzyne")),
    AirportEntry("BRQ", "Brno", "Brno-Tuřany Airport", "Czechia", ("turany",)),
    AirportEntry("OSR", "Ostrava", "Leoš Janáček Airport", "Czechia", ("mosnov",)),
    AirportEntry("VIE", "Vienna", "Vienna International", "Austria", ("wien", "viyana", "viden", "schwechat")),
    AirportEntry("SZG", "Salzburg", "Salzburg Airport", "Austria"),
    AirportEntry("INN", "Innsbruck", "Innsbruck Airport", "Austria"),
    AirportEntry("BTS", "Bratislava", "M. R. Štefánik Airport", "Slovakia"),
    AirportEntry("KSC", "Košice", "Košice International", "Slovakia", ("kosice",)),
    AirportEntry("BUD", "Budapest", "Ferenc Liszt Airport", "Hungary", ("budapeste", "budapest", "ferihegy")),
    AirportEntry("BER", "Berlin", "Berlin Brandenburg", "Germany", ("berlín",)),
    AirportEntry("MUC", "Munich", "Munich Airport", "Germany", ("munchen", "munih", "mnichov")),
    AirportEntry("FRA", "Frankfurt", "Frankfurt Airport", "Germany", ("frankfurt am main",)),
    AirportEntry("HAM", "Hamburg", "Hamburg Airport", "Germany"),
    AirportEntry("DUS", "Düsseldorf", "Düsseldorf Airport", "Germany", ("dusseldorf",)),
    AirportEntry("CGN", "Cologne", "Cologne Bonn Airport", "Germany", ("koln", "kolín", "koeln")),
    AirportEntry("STR", "Stuttgart", "Stuttgart Airport", "Germany"),
    AirportEntry("NUE", "Nuremberg", "Nuremberg Airport", "Germany", ("nurnberg", "norimberk")),
    AirportEntry("WAW", "Warsaw", "Warsaw Chopin Airport", "Poland", ("varsova", "varsava", "warszawa", "chopin")),
    AirportEntry("KRK", "Krakow", "John Paul II Airport", "Poland", ("kraków", "krakow", "krakov")),
    AirportEntry("GDN", "Gdansk", "Gdańsk Lech Wałęsa", "Poland", ("gdańsk",)),
    AirportEntry("WRO", "Wroclaw", "Wrocław Airport", "Poland", ("wrocław", "vratislav")),
    AirportEntry("KTW", "Katowice", "Katowice Airport", "Poland"),
    AirportEntry("ZRH", "Zurich", "Zurich Airport", "Switzerland", ("zurih", "zürich", "curych")),
    AirportEntry("GVA", "Geneva", "Geneva Airport", "Switzerland", ("cenevre", "zeneva", "geneve")),
    AirportEntry("BSL", "Basel", "EuroAirport Basel-Mulhouse", "Switzerland", ("basilej", "mulhouse")),
    # Turkey
    AirportEntry("IST", "Istanbul", "Istanbul Airport", "Turkey", ("istanbul", "i̇stanbul", "turkiye", "turkey")),
    AirportEntry("SAW", "Istanbul", "Sabiha Gökçen Airport", "Turkey", ("sabiha", "sabiha gokcen", "istanbul asian", "anadolu"), primary=False),
    AirportEntry("AYT", "Antalya", "Antalya Airport", "Turkey", ("alanya", "belek", "side", "kemer")),
    AirportEntry("ESB", "Ankara", "Esenboğa Airport", "Turkey", ("esenboga",)),
    AirportEntry("ADB", "Izmir", "Adnan Menderes Airport", "Turkey", ("i̇zmir", "izmir", "cesme", "kusadasi")),
    AirportEntry("BJV", "Bodrum", "Milas-Bodrum Airport", "Turkey", ("milas",)),
    AirportEntry("DLM", "Dalaman", "Dalaman Airport", "Turkey", ("marmaris", "fethiye", "oludeniz")),
    AirportEntry("GZP", "Alanya", "Gazipaşa-Alanya Airport", "Turkey", ("gazipasa",), primary=False),
    AirportEntry("TZX", "Trabzon", "Trabzon Airport", "Turkey"),
    AirportEntry("ASR", "Kayseri", "Erkilet Airport", "Turkey", ("kapadokya", "cappadocia", "goreme")),
    AirportEntry("NAV", "Nevşehir", "Kapadokya Airport", "Turkey", ("nevsehir", "cappadocia", "kapadokya"), primary=False),
    AirportEntry("COV", "Adana / Mersin (Çukurova)", "Çukurova International Airport", "Turkey", ("adana", "cukurova", "çukurova", "mersin", "tarsus")),
    AirportEntry("ADA", "Adana (Former / Closed)", "Adana Şakirpaşa Airport (Closed — verify COV)", "Turkey", ("adana sakirpasa", "sakirpasa"), primary=False),
    AirportEntry("GZT", "Gaziantep", "Gaziantep Airport", "Turkey"),
    AirportEntry("VAN", "Van", "Ferit Melen Airport", "Turkey"),
    AirportEntry("ECN", "Ercan", "Ercan International (North Cyprus)", "Cyprus", ("lefkoşa", "lefkosa", "kibris", "nicosia", "kyrenia", "girne"), primary=False),
    # Western Europe
    AirportEntry("LHR", "London", "Heathrow Airport", "United Kingdom", ("londra", "londyn", "heathrow", "uk")),
    AirportEntry("LGW", "London", "Gatwick Airport", "United Kingdom", ("gatwick", "londra"), primary=False),
    AirportEntry("STN", "London", "Stansted Airport", "United Kingdom", ("stansted", "londra"), primary=False),
    AirportEntry("LTN", "London", "Luton Airport", "United Kingdom", ("luton", "londra"), primary=False),
    AirportEntry("MAN", "Manchester", "Manchester Airport", "United Kingdom"),
    AirportEntry("EDI", "Edinburgh", "Edinburgh Airport", "United Kingdom", ("edinburgh", "iskocya", "scotland")),
    AirportEntry("DUB", "Dublin", "Dublin Airport", "Ireland", ("irlanda",)),
    AirportEntry("CDG", "Paris", "Charles de Gaulle Airport", "France", ("fransa", "roissy")),
    AirportEntry("ORY", "Paris", "Orly Airport", "France", ("orly",), primary=False),
    AirportEntry("NCE", "Nice", "Côte d'Azur Airport", "France", ("nis", "cote dazur", "monaco", "cannes")),
    AirportEntry("MRS", "Marseille", "Marseille Provence", "France", ("marsilya",)),
    AirportEntry("LYS", "Lyon", "Lyon-Saint Exupéry", "France"),
    AirportEntry("AMS", "Amsterdam", "Schiphol Airport", "Netherlands", ("hollanda", "schiphol")),
    AirportEntry("EIN", "Eindhoven", "Eindhoven Airport", "Netherlands"),
    AirportEntry("BRU", "Brussels", "Brussels Airport", "Belgium", ("bruksel", "brusel", "belcika", "belgium")),
    AirportEntry("CRL", "Charleroi", "Brussels South Charleroi", "Belgium", ("bruksel charleroi",), primary=False),
    AirportEntry("LUX", "Luxembourg", "Luxembourg Airport", "Luxembourg", ("luksemburg", "lucemburk")),
    # Southern Europe & Mediterranean
    AirportEntry("FCO", "Rome", "Fiumicino Airport", "Italy", ("roma", "rim", "fiumicino", "italya")),
    AirportEntry("CIA", "Rome", "Ciampino Airport", "Italy", ("ciampino", "roma"), primary=False),
    AirportEntry("MXP", "Milan", "Malpensa Airport", "Italy", ("milano", "milán", "malpensa")),
    AirportEntry("BGY", "Milan", "Bergamo Orio al Serio", "Italy", ("bergamo", "milano"), primary=False),
    AirportEntry("LIN", "Milan", "Linate Airport", "Italy", ("linate", "milano"), primary=False),
    AirportEntry("VCE", "Venice", "Marco Polo Airport", "Italy", ("venedik", "benatky", "venezia")),
    AirportEntry("NAP", "Naples", "Naples International", "Italy", ("napoli", "neapol", "amalfi", "sorrento")),
    AirportEntry("FLR", "Florence", "Peretola Airport", "Italy", ("floransa", "florencie", "firenze", "tuscany")),
    AirportEntry("BLQ", "Bologna", "Guglielmo Marconi", "Italy", ("bolonya",)),
    AirportEntry("PSA", "Pisa", "Pisa International", "Italy"),
    AirportEntry("CTA", "Catania", "Fontanarossa Airport", "Italy", ("katanya", "sicily", "sicilya", "etna")),
    AirportEntry("PMO", "Palermo", "Falcone Borsellino", "Italy", ("sicily", "sicilya")),
    AirportEntry("CAG", "Cagliari", "Cagliari Elmas", "Italy", ("sardinia", "sardinya", "sardegna")),
    AirportEntry("OLB", "Olbia", "Olbia Costa Smeralda", "Italy", ("sardinia", "sardinya"), primary=False),
    AirportEntry("BRI", "Bari", "Bari Karol Wojtyła", "Italy", ("puglia",)),
    AirportEntry("BCN", "Barcelona", "El Prat Airport", "Spain", ("barselona", "ispanya", "spain")),
    AirportEntry("MAD", "Madrid", "Adolfo Suárez Madrid-Barajas", "Spain", ("madríd", "ispanya")),
    AirportEntry("PMI", "Palma de Mallorca", "Palma de Mallorca Airport", "Spain", ("mallorca", "mayorka", "palma", "balearic")),
    AirportEntry("IBZ", "Ibiza", "Ibiza Airport", "Spain", ("ibiza",)),
    AirportEntry("AGP", "Málaga", "Málaga-Costa del Sol", "Spain", ("malaga", "marbella", "costa del sol")),
    AirportEntry("SVQ", "Seville", "Seville Airport", "Spain", ("sevilla",)),
    AirportEntry("VLC", "Valencia", "Valencia Airport", "Spain", ("valensiya",)),
    AirportEntry("ALC", "Alicante", "Alicante-Elche Airport", "Spain", ("benidorm",)),
    AirportEntry("TFS", "Tenerife", "Tenerife South Airport", "Spain", ("kanarya", "canary", "tenerife south")),
    AirportEntry("TFN", "Tenerife", "Tenerife North Airport", "Spain", ("tenerife north",), primary=False),
    AirportEntry("LPA", "Gran Canaria", "Gran Canaria Airport", "Spain", ("las palmas", "canary", "kanarya")),
    AirportEntry("ACE", "Lanzarote", "César Manrique-Lanzarote", "Spain", ("canary", "kanarya")),
    AirportEntry("FUE", "Fuerteventura", "Fuerteventura Airport", "Spain", ("canary", "kanarya")),
    AirportEntry("LIS", "Lisbon", "Humberto Delgado Airport", "Portugal", ("lizbon", "lisabon", "portekiz")),
    AirportEntry("OPO", "Porto", "Francisco Sá Carneiro", "Portugal", ("oport",)),
    AirportEntry("FAO", "Faro", "Faro Airport", "Portugal", ("algarve",)),
    AirportEntry("FNC", "Madeira", "Cristiano Ronaldo Madeira", "Portugal", ("funchal",)),
    AirportEntry("PDL", "Azores", "Ponta Delgada Airport", "Portugal", ("azory", "azorlar", "ponta delgada")),
    AirportEntry("ATH", "Athens", "Eleftherios Venizelos", "Greece", ("atina", "ateny", "yunanistan", "greece")),
    AirportEntry("SKG", "Thessaloniki", "Makedonia Airport", "Greece", ("selanik", "solun")),
    AirportEntry("HER", "Heraklion", "Nikos Kazantzakis", "Greece", ("crete", "girit", "kreta", "kandiye")),
    AirportEntry("CHQ", "Chania", "Chania International", "Greece", ("hanya", "crete", "girit"), primary=False),
    AirportEntry("RHO", "Rhodes", "Rhodes International", "Greece", ("rodos",)),
    AirportEntry("JTR", "Santorini", "Santorini National Airport", "Greece", ("thira",)),
    AirportEntry("JMK", "Mykonos", "Mykonos Airport", "Greece", ("mikonos",)),
    AirportEntry("CFU", "Corfu", "Ioannis Kapodistrias", "Greece", ("korfu", "kerkyra")),
    AirportEntry("ZTH", "Zakynthos", "Zakynthos International", "Greece", ("zante",)),
    AirportEntry("KGS", "Kos", "Kos International", "Greece", ("istankoy",)),
    AirportEntry("MLA", "Malta", "Malta International Airport", "Malta", ("valletta",)),
    AirportEntry("LCA", "Larnaca", "Larnaca International", "Cyprus", ("larnaka", "kibris", "cyprus")),
    AirportEntry("PFO", "Paphos", "Paphos International", "Cyprus", ("baf", "kibris"), primary=False),
    # Balkans & Eastern Europe & Nordics
    AirportEntry("BEG", "Belgrade", "Nikola Tesla Airport", "Serbia", ("belgrad", "belehrad")),
    AirportEntry("ZAG", "Zagreb", "Franjo Tuđman Airport", "Croatia", ("hirvatistan", "croatia")),
    AirportEntry("DBV", "Dubrovnik", "Dubrovnik Airport", "Croatia"),
    AirportEntry("SPU", "Split", "Split Airport", "Croatia"),
    AirportEntry("TIA", "Tirana", "Tirana International", "Albania", ("tiran", "arnavutluk")),
    AirportEntry("TGD", "Podgorica", "Podgorica Airport", "Montenegro", ("karadag",)),
    AirportEntry("TIV", "Tivat", "Tivat Airport", "Montenegro", ("kotor", "budva")),
    AirportEntry("SOF", "Sofia", "Sofia Airport", "Bulgaria", ("sofya", "bulgaristan")),
    AirportEntry("VAR", "Varna", "Varna Airport", "Bulgaria", ("golden sands",)),
    AirportEntry("BOJ", "Burgas", "Burgas Airport", "Bulgaria", ("sunny beach",)),
    AirportEntry("OTP", "Bucharest", "Henri Coandă Airport", "Romania", ("bukres", "bukurest", "romanya")),
    AirportEntry("SKP", "Skopje", "Skopje International", "North Macedonia", ("uskup", "makedonya")),
    AirportEntry("SJJ", "Sarajevo", "Sarajevo International", "Bosnia and Herzegovina", ("saraybosna",)),
    AirportEntry("LJU", "Ljubljana", "Ljubljana Jože Pučnik", "Slovenia", ("lublana",)),
    AirportEntry("CPH", "Copenhagen", "Copenhagen Airport", "Denmark", ("kopenhag", "kodan", "danimarka")),
    AirportEntry("ARN", "Stockholm", "Arlanda Airport", "Sweden", ("stokholm", "isvec")),
    AirportEntry("OSL", "Oslo", "Oslo Gardermoen", "Norway", ("norvec",)),
    AirportEntry("HEL", "Helsinki", "Helsinki-Vantaa", "Finland", ("finlandiya",)),
    AirportEntry("KEF", "Reykjavik", "Keflavík International", "Iceland", ("izlanda", "iceland", "reykjavík")),
    AirportEntry("RIX", "Riga", "Riga International", "Latvia"),
    AirportEntry("TLL", "Tallinn", "Tallinn Airport", "Estonia"),
    AirportEntry("VNO", "Vilnius", "Vilnius Airport", "Lithuania"),
    AirportEntry("GYD", "Baku", "Heydar Aliyev International", "Azerbaijan", ("baku", "azerbaycan")),
    AirportEntry("TBS", "Tbilisi", "Shota Rustaveli Airport", "Georgia", ("tiflis", "gurcistan")),
    AirportEntry("BUS", "Batumi", "Batumi International", "Georgia", ("batum",)),
    # Caribbean & Dominican Republic & Mexico
    AirportEntry("PUJ", "Punta Cana", "Punta Cana International", "Dominican Republic", ("dominik", "dominican", "dominikanska", "bavaro", "bayahibe")),
    AirportEntry("SDQ", "Santo Domingo", "Las Américas International", "Dominican Republic", ("dominik", "dominican"), primary=False),
    AirportEntry("POP", "Puerto Plata", "Gregorio Luperón", "Dominican Republic", ("dominik", "dominican"), primary=False),
    AirportEntry("LRM", "La Romana", "La Romana International", "Dominican Republic", ("dominik", "bayahibe"), primary=False),
    AirportEntry("CUN", "Cancún", "Cancún International", "Mexico", ("cancun", "kankun", "riviera maya", "playa del carmen", "tulum", "meksika")),
    AirportEntry("MEX", "Mexico City", "Benito Juárez Airport", "Mexico", ("meksiko", "cdmx")),
    AirportEntry("HAV", "Havana", "José Martí International", "Cuba", ("kuba", "cuba")),
    AirportEntry("VRA", "Varadero", "Juan Gualberto Gómez", "Cuba", ("kuba", "cuba")),
    AirportEntry("MBJ", "Montego Bay", "Sangster International", "Jamaica", ("jamaika",)),
    AirportEntry("NAS", "Nassau", "Lynden Pindling", "Bahamas", ("bahamalar",)),
    AirportEntry("AUA", "Aruba", "Queen Beatrix", "Aruba"),
    AirportEntry("CUR", "Curaçao", "Hato International", "Curaçao", ("curacao",)),
    AirportEntry("SXM", "Sint Maarten", "Princess Juliana", "Sint Maarten", ("st maarten", "saint martin")),
    AirportEntry("BGI", "Bridgetown", "Grantley Adams", "Barbados", ("barbados",)),
    AirportEntry("SJU", "San Juan", "Luis Muñoz Marín", "Puerto Rico", ("porto riko",)),
    AirportEntry("PTY", "Panama City", "Tocumen International", "Panama"),
    AirportEntry("SJO", "San José", "Juan Santamaría", "Costa Rica", ("kosta rika", "costa rica")),
    # North & South America
    AirportEntry("JFK", "New York", "John F. Kennedy International", "United States", ("nyc", "new york city", "manhattan", "usa")),
    AirportEntry("EWR", "New York / Newark", "Newark Liberty International", "United States", ("newark", "nyc", "new york"), primary=False),
    AirportEntry("LGA", "New York", "LaGuardia Airport", "United States", ("laguardia", "nyc"), primary=False),
    AirportEntry("MIA", "Miami", "Miami International", "United States", ("florida",)),
    AirportEntry("MCO", "Orlando", "Orlando International", "United States", ("disney", "florida")),
    AirportEntry("LAX", "Los Angeles", "Los Angeles International", "United States", ("la", "california")),
    AirportEntry("SFO", "San Francisco", "San Francisco International", "United States"),
    AirportEntry("LAS", "Las Vegas", "Harry Reid International", "United States"),
    AirportEntry("ORD", "Chicago", "O'Hare International", "United States"),
    AirportEntry("BOS", "Boston", "Logan International", "United States"),
    AirportEntry("IAD", "Washington D.C.", "Dulles International", "United States", ("washington",)),
    AirportEntry("YYZ", "Toronto", "Toronto Pearson", "Canada", ("kanada",)),
    AirportEntry("YVR", "Vancouver", "Vancouver International", "Canada"),
    AirportEntry("YUL", "Montreal", "Montréal-Trudeau", "Canada"),
    AirportEntry("GRU", "São Paulo", "Guarulhos International", "Brazil", ("sao paulo", "brezilya")),
    AirportEntry("GIG", "Rio de Janeiro", "Galeão International", "Brazil", ("rio", "brezilya")),
    AirportEntry("EZE", "Buenos Aires", "Ezeiza International", "Argentina", ("arjantin",)),
    AirportEntry("BOG", "Bogotá", "El Dorado International", "Colombia", ("bogota", "kolombiya")),
    AirportEntry("LIM", "Lima", "Jorge Chávez International", "Peru"),
    # Middle East & Africa & Indian Ocean
    AirportEntry("DXB", "Dubai", "Dubai International", "UAE", ("bae", "dubaj", "emirates")),
    AirportEntry("AUH", "Abu Dhabi", "Zayed International", "UAE", ("abu dabi", "bae")),
    AirportEntry("DOH", "Doha", "Hamad International", "Qatar", ("katar",)),
    AirportEntry("MCT", "Muscat", "Muscat International", "Oman", ("umman", "maskat")),
    AirportEntry("AMM", "Amman", "Queen Alia International", "Jordan", ("urdun", "petra")),
    AirportEntry("AQJ", "Aqaba", "King Hussein International", "Jordan", ("akabe", "wadi rum")),
    AirportEntry("TLV", "Tel Aviv", "Ben Gurion Airport", "Israel", ("israil",)),
    AirportEntry("HRG", "Hurghada", "Hurghada International", "Egypt", ("hurgada", "misir", "egypt", "egypta")),
    AirportEntry("SSH", "Sharm El Sheikh", "Sharm El Sheikh International", "Egypt", ("sarm el seyh", "sharm", "misir", "egypt")),
    AirportEntry("RMF", "Marsa Alam", "Marsa Alam International", "Egypt", ("misir", "egypt")),
    AirportEntry("CAI", "Cairo", "Cairo International", "Egypt", ("kahire", "kahira", "misir")),
    AirportEntry("CMN", "Casablanca", "Mohammed V Airport", "Morocco", ("kazablanka", "fas")),
    AirportEntry("RAK", "Marrakesh", "Marrakesh Menara", "Morocco", ("marakes", "marrakech", "fas")),
    AirportEntry("AGA", "Agadir", "Agadir-Al Massira", "Morocco", ("fas",)),
    AirportEntry("TUN", "Tunis", "Tunis-Carthage", "Tunisia", ("tunus",)),
    AirportEntry("DJE", "Djerba", "Djerba-Zarzis", "Tunisia", ("cerbe", "tunus")),
    AirportEntry("MIR", "Monastir", "Monastir Habib Bourguiba", "Tunisia", ("tunus",)),
    AirportEntry("ZNZ", "Zanzibar", "Abeid Amani Karume", "Tanzania", ("tanzanya",)),
    AirportEntry("MBA", "Mombasa", "Moi International", "Kenya", ("kenya",)),
    AirportEntry("NBO", "Nairobi", "Jomo Kenyatta", "Kenya"),
    AirportEntry("CPT", "Cape Town", "Cape Town International", "South Africa", ("guney afrika",)),
    AirportEntry("JNB", "Johannesburg", "O. R. Tambo", "South Africa"),
    AirportEntry("MRU", "Mauritius", "Sir Seewoosagur Ramgoolam", "Mauritius", ("morisyus",)),
    AirportEntry("SEZ", "Seychelles", "Seychelles International", "Seychelles", ("seyseller", "mahe")),
    AirportEntry("MLE", "Malé / Maldives", "Velana International", "Maldives", ("maldivler", "maldives", "maledivy", "male")),
    AirportEntry("SID", "Sal (Cape Verde)", "Amílcar Cabral", "Cape Verde", ("cabo verde", "kapverdy", "yesil burun")),
    AirportEntry("BVC", "Boa Vista", "Aristides Pereira", "Cape Verde", ("cabo verde", "kapverdy")),
    # Asia & Oceania
    AirportEntry("BKK", "Bangkok", "Suvarnabhumi Airport", "Thailand", ("tayland", "thajsko", "suvarnabhumi")),
    AirportEntry("HKT", "Phuket", "Phuket International", "Thailand", ("tayland", "thajsko", "puket")),
    AirportEntry("KBV", "Krabi", "Krabi International", "Thailand", ("tayland", "thajsko")),
    AirportEntry("USM", "Koh Samui", "Samui Airport", "Thailand", ("samui", "tayland")),
    AirportEntry("DPS", "Bali", "Ngurah Rai (Denpasar)", "Indonesia", ("denpasar", "endonezya", "indonesie", "ubud")),
    AirportEntry("SIN", "Singapore", "Changi Airport", "Singapore", ("singapur", "changi")),
    AirportEntry("KUL", "Kuala Lumpur", "Kuala Lumpur International", "Malaysia", ("malezya",)),
    AirportEntry("CMB", "Colombo", "Bandaranaike International", "Sri Lanka", ("sri lanka",)),
    AirportEntry("DEL", "Delhi", "Indira Gandhi International", "India", ("new delhi", "hindistan")),
    AirportEntry("BOM", "Mumbai", "Chhatrapati Shivaji", "India", ("bombay", "hindistan")),
    AirportEntry("GOI", "Goa", "Goa International", "India", ("hindistan",)),
    AirportEntry("SGN", "Ho Chi Minh City", "Tan Son Nhat", "Vietnam", ("saigon",)),
    AirportEntry("HAN", "Hanoi", "Noi Bai International", "Vietnam"),
    AirportEntry("DAD", "Da Nang", "Da Nang International", "Vietnam"),
    AirportEntry("MNL", "Manila", "Ninoy Aquino", "Philippines", ("filipinler",)),
    AirportEntry("CEB", "Cebu", "Mactan-Cebu", "Philippines", ("filipinler",)),
    AirportEntry("HKG", "Hong Kong", "Hong Kong International", "Hong Kong"),
    AirportEntry("TPE", "Taipei", "Taoyuan International", "Taiwan", ("tayvan",)),
    AirportEntry("HND", "Tokyo", "Haneda Airport", "Japan", ("japonya", "japonsko", "tokio")),
    AirportEntry("NRT", "Tokyo", "Narita International", "Japan", ("narita", "tokio", "japonya"), primary=False),
    AirportEntry("KIX", "Osaka", "Kansai International", "Japan", ("kyoto", "japonya")),
    AirportEntry("ICN", "Seoul", "Incheon International", "South Korea", ("seul", "kore", "korea")),
    AirportEntry("SYD", "Sydney", "Sydney Kingsford Smith", "Australia", ("avustralya", "sidney")),
    AirportEntry("MEL", "Melbourne", "Melbourne Airport", "Australia", ("avustralya",)),
    AirportEntry("AKL", "Auckland", "Auckland Airport", "New Zealand", ("yeni zelanda",)),
)

_BY_IATA: dict[str, AirportEntry] = {a.iata: a for a in AIRPORTS}


def _normalize(text: str) -> str:
    """Lowercase, fold Turkish dotless-i and strip diacritics for fuzzy matching."""
    s = (text or "").strip().replace("İ", "i").replace("I", "i").replace("ı", "i")
    s = s.lower()
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9\s]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _score_entry(entry: AirportEntry, norm_q: str) -> int:
    if not norm_q:
        return 0
    iata_n = entry.iata.lower()
    city_n = _normalize(entry.city)
    country_n = _normalize(entry.country)
    airport_n = _normalize(entry.airport_name)
    aliases_n = [_normalize(a) for a in entry.aliases]

    bonus = 2 if entry.primary else 0
    if norm_q == iata_n:
        return 120 + bonus
    if norm_q == city_n:
        return 110 + bonus
    if norm_q in aliases_n:
        return 100 + bonus
    if city_n.startswith(norm_q):
        return 85 + bonus
    if any(a.startswith(norm_q) for a in aliases_n):
        return 75 + bonus
    if iata_n.startswith(norm_q):
        return 70 + bonus
    if norm_q in city_n:
        return 60 + bonus
    if any(norm_q in a for a in aliases_n):
        return 55 + bonus
    if norm_q in airport_n:
        return 45 + bonus
    if norm_q in country_n:
        return 30 + bonus
    return 0


def search_airports(query: str, limit: int = 8) -> list[dict[str, str]]:
    """Return top matching airports for autocomplete UI."""
    norm_q = _normalize(query)
    if not norm_q:
        # Popular defaults when input is focused/empty
        featured = ("PRG", "IST", "PUJ", "FCO", "BCN", "AYT", "DXB", "CUN")
        return [_BY_IATA[c].to_dict() for c in featured if c in _BY_IATA][:limit]

    scored: list[tuple[int, str, AirportEntry]] = []
    for entry in AIRPORTS:
        sc = _score_entry(entry, norm_q)
        if sc > 0:
            scored.append((sc, entry.iata, entry))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [item[2].to_dict() for item in scored[: max(1, min(25, limit))]]


def resolve_airport_input(raw: str, field_name: str = "airport") -> str:
    """Resolve an IATA code, autocomplete label, or city name to a 3-letter uppercase IATA code.

    Examples:
        "PRG" -> "PRG"
        "Punta Cana" -> "PUJ"
        "PUJ — Punta Cana, Dominican Republic (...)" -> "PUJ"
        "İstanbul" -> "IST"
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        raise ValueError(f"Empty {field_name}. Enter a city name (e.g., Punta Cana) or 3-letter IATA code (e.g., PUJ).")

    upper = cleaned.upper()
    if IATA_RE.match(upper):
        return upper

    # Accept autocomplete labels like "PUJ — Punta Cana..." or "Punta Cana (PUJ)"
    m_prefix = PREFIX_IATA_RE.match(upper)
    if m_prefix:
        return m_prefix.group(1)
    m_paren = PAREN_IATA_RE.search(upper)
    if m_paren:
        return m_paren.group(1)

    matches = search_airports(cleaned, limit=5)
    if matches:
        return matches[0]["iata"]

    raise ValueError(
        f"Could not find an airport for {field_name} '{cleaned}'. "
        "Pick a suggestion from the dropdown or enter a 3-letter IATA code (e.g., PUJ, PRG, IST)."
    )
