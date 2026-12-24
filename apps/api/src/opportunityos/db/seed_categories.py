import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.db.models import Category
from opportunityos.db.session import get_session_factory

CANONICAL_CATEGORIES: list[dict] = [
    {
        "slug": "hackathon",
        "name_en": "Hackathons",
        "sort_order": 1,
        "description_en": "Time-boxed building sprints and innovation events.",
    },
    {
        "slug": "competition",
        "name_en": "Competitions",
        "sort_order": 2,
        "description_en": "Global contests, challenges, and olympiads.",
    },
    {
        "slug": "scholarship",
        "name_en": "Scholarships",
        "sort_order": 3,
        "description_en": "Tuition and educational financial aid awards.",
    },
    {
        "slug": "internship",
        "name_en": "Internships",
        "sort_order": 4,
        "description_en": "Structured short-term work and training placements.",
    },
    {
        "slug": "fellowship",
        "name_en": "Fellowships",
        "sort_order": 5,
        "description_en": "Funded leadership, policy, or professional programs.",
    },
    {
        "slug": "research_program",
        "name_en": "Research Programs",
        "sort_order": 6,
        "description_en": "Lab placements, REUs, and academic research tracks.",
    },
    {
        "slug": "grant",
        "name_en": "Grants",
        "sort_order": 7,
        "description_en": "Non-dilutive funding for projects, science, or nonprofits.",
    },
    {
        "slug": "funding",
        "name_en": "Funding",
        "sort_order": 8,
        "description_en": "Accelerators, venture programs, and seed capital.",
    },
    {
        "slug": "startup_challenge",
        "name_en": "Startup Challenges",
        "sort_order": 9,
        "description_en": "Pitch competitions and early-stage venture challenges.",
    },
    {
        "slug": "award",
        "name_en": "Awards",
        "sort_order": 10,
        "description_en": "Recognition prizes and honors across disciplines.",
    },
    {
        "slug": "course",
        "name_en": "Courses",
        "sort_order": 11,
        "description_en": "Open courses, bootcamps, and structured learning programs.",
    },
    {
        "slug": "developer_program",
        "name_en": "Developer Programs",
        "sort_order": 12,
        "description_en": "Credits, ambassador, and ecosystem builder programs.",
    },
    {
        "slug": "conference",
        "name_en": "Conferences",
        "sort_order": 13,
        "description_en": "Summits, CFPs, and technical or academic conferences.",
    },
    {
        "slug": "exchange_program",
        "name_en": "Exchange Programs",
        "sort_order": 14,
        "description_en": "International academic and cultural mobility programs.",
    },
    {
        "slug": "volunteering",
        "name_en": "Volunteering",
        "sort_order": 15,
        "description_en": "Civic, open-source, and global service opportunities.",
    },
]


async def seed_categories(session: AsyncSession) -> int:
    created = 0
    for item in CANONICAL_CATEGORIES:
        existing = await session.scalar(select(Category).where(Category.slug == item["slug"]))
        if existing is None:
            session.add(Category(**item, labels_i18n={"en": item["name_en"]}, is_active=True))
            created += 1
    await session.commit()
    return created


async def _main() -> None:
    session_factory = get_session_factory()
    async with session_factory() as session:
        count = await seed_categories(session)
        print(f"Seeded {count} new categories (total canonical: {len(CANONICAL_CATEGORIES)}).")


if __name__ == "__main__":
    asyncio.run(_main())
