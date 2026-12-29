"""Build sample_docs/kitchen-and-fire-safety.pdf. Needs the dev extra (fpdf2).

Every page has the same header and a numbered footer, so the sample also exercises the
cleaning step.
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

from fpdf import FPDF

DEFAULT_OUTPUT = Path(__file__).parents[1] / "sample_docs" / "kitchen-and-fire-safety.pdf"

PAGES = [
    (
        "About this manual",
        "This manual is for the kitchen team and for everyone who may have to help guests "
        "leave the building. The Pelican and Teacup is a fictional hotel, so do not use this "
        "text as real safety advice.",
        "The head chef, Bettina Quill, is responsible for food safety. The duty manager is "
        "responsible for fire safety on each shift. New staff read this manual in their first "
        "week and sign the sheet on the kitchen door.",
        "Wash your hands when you enter the kitchen, after touching raw food and after every "
        "break. Tie long hair back. Cover cuts with a blue plaster, because blue is easy to "
        "see if it falls into food.",
    ),
    (
        "Storing food",
        "Fridges must stay between 1 and 4 degrees. Freezers must stay at minus 18 degrees or "
        "colder. Check both at 06:00 and at 18:00 and write the numbers on the chart. If a "
        "fridge is warmer than 8 degrees, move the food and tell the head chef.",
        "Keep raw meat on the lowest shelf so it cannot drip on anything. Label every opened "
        "packet with the date. Cooked leftovers are kept for two days and then thrown away.",
        "Deliveries come to the back gate between 05:30 and 07:30. Refuse chilled goods that "
        "arrive warmer than 7 degrees, and note it on the delivery slip.",
    ),
    (
        "Cooking and allergens",
        "Cook chicken and minced meat until the centre reaches 75 degrees. Hot food waiting to "
        "be served must stay above 63 degrees. Reheat a dish only once.",
        "Meals for guests with an allergy are made on the purple boards with the purple "
        "knives. One cook makes the whole plate and carries it to the table in person. The "
        "yellow slip stays with the plate.",
        "If a guest has an allergic reaction, call the emergency services first, then the duty "
        "manager. There are two adrenaline pens in the first aid box beside the pastry oven.",
    ),
    (
        "If there is a fire",
        "Press the nearest red alarm button and shout. Do not stop to collect belongings. "
        "Close doors behind you but do not lock them. Never use the lift.",
        "Everybody meets at the bandstand across the road. The front desk brings the guest "
        "list and the duty manager counts people. Nobody goes back in until the fire crew "
        "says so.",
        "For burning oil, switch off the heat and use the fire blanket on the wall by the "
        "fryer. Never pour water on it. Use the black extinguisher for electrical fires. If "
        "the flames are larger than a waste bin, leave.",
    ),
    (
        "Drills and checks",
        "The alarm is tested every Wednesday at 10:15. It rings for less than a minute and "
        "guests do not need to leave. A full evacuation drill takes place twice a year, in "
        "March and in October.",
        "Extinguishers are inspected each January by an outside company. The kitchen hood is "
        "cleaned by the team every Friday and by a specialist every six months.",
        "Report a burn, cut or fall in the accident book on the same day, even if it seems "
        "small. The book is in the drawer under the kitchen phone.",
    ),
]


class Manual(FPDF):
    def header(self) -> None:
        self.set_font("Helvetica", size=9)
        self.cell(0, 8, "Pelican and Teacup Hotel - Kitchen and Fire Safety Manual", align="C")
        self.ln(14)

    def footer(self) -> None:
        self.set_y(-15)
        self.set_font("Helvetica", size=9)
        self.cell(0, 8, f"Internal use only - Page {self.page_no()} of {len(PAGES)}", align="C")


def main() -> None:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    pdf = Manual()
    # A fixed date gives the same file again, as long as the fpdf2 version is the same.
    pdf.set_creation_date(datetime(2026, 1, 1, tzinfo=timezone.utc))
    for title, *paragraphs in PAGES:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(0, 10, title)
        pdf.ln(14)
        pdf.set_font("Helvetica", size=11)
        for paragraph in paragraphs:
            pdf.multi_cell(0, 6, paragraph)
            pdf.ln(4)
    pdf.output(str(output))


if __name__ == "__main__":
    main()
