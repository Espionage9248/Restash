# Reading the scores

`restash_score` is a percentile rank from 1 to 100, so a score greater than 90 is roughly the top
10% of your library.

It's a daily rank, not a fixed measure of how much you'll like something. A score can change when
nothing about the scene did, because the rest of the library moved around it, and a few daily
"wildcards" are placed between 85 and 95 on purpose. `restash_raw` holds the score before ranking and
wildcards. It's only saved when `restash_score` changes, so it can lag slightly.

A low score doesn't always mean that a scene is a poor match. A scene you watched in the last few
days ranks near the bottom until its cooldown wears off.

## Filter by score in Stash

You need Stash v0.32.0 or later to filter scenes by score. Performer filters also work on earlier
versions.

1. On the **Scenes** or **Performers** page, open the filter dialog (press `f`).
2. Expand **Custom Fields**.
3. Enter `restash_score` as the field, select **is greater than**, and enter `90`.
4. Select the green check mark to add the condition, and then select **Apply**.

To reuse the filter, select **Save…** in the same dialog. You can combine the score with any other
condition, such as a tag or a duration.

!!! note "Filtering, not sorting"
    Stash can filter by custom field, but it can't sort by one. A filtered page keeps whichever sort
    order you selected. To see results in score order, do one of the following:

    - For scenes, select **Fresh** in the navigation menu. See [The Fresh page](usage.md#the-fresh-page).
    - Turn on the **rating100 mirror** (see [Settings](settings.md)) and sort by *Rating*,
      descending. The mirror overwrites your manual ratings, so read
      [Mirroring to rating100](usage.md#mirroring-to-rating100) first.
    - Sort client-side through the API.

    The `custom_fields` score remains the canonical, non-destructive signal.

## Read scores through the API

To filter on the server, pass a `custom_fields` condition. `BETWEEN` includes both ends:

```graphql
query {
  findScenes(
    scene_filter: {
      custom_fields: [{ field: "restash_score", modifier: BETWEEN, value: [90, 100] }]
    }
    filter: { per_page: 50 }
  ) {
    count
    scenes { id title custom_fields }
  }
}
```

The results aren't in score order, so sort them client-side on `restash_score`. For performers, use
`findPerformers` with `performer_filter`.

See **[What gets written](index.md#what-gets-written)** for the full list of `restash_*` keys and
their types.
