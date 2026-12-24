
import asyncio

from backend.llm.client import generate_response


async def main():
    answer = await generate_response(
        messages=[
            {
                "role": "user",
                "content": "In one sentence, explain how Peter Parker became Spider-Man.",
            }
        ]
    )

    print("\n--- LITELLM RESPONSE ---")
    print(answer)


if __name__ == "__main__":
    asyncio.run(main())
