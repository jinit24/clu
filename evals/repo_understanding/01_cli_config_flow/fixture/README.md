# Inventory command

`python -m app inventory [--page N]` lists inventory entries. The API client
fetches entries in pages. Default page size is 25; `--page` selects a page
number starting at one. The page-size setting is currently internal.
