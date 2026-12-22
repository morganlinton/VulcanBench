"""The Hamel Test: would your benchmark survive the criticisms in Hamel Husain and
Antaripa Saha's "Lies, Damned Lies, and AI Benchmarks"?

``bench`` reads a benchmark, ``checks`` holds one check per criticism, ``review``
asks a model about each task, ``reading`` picks the traces a person should read,
and ``commands`` ties them together and remembers the last result.
User guide: docs/HAMEL_TEST.md. This is VulcanBench's reading of the post, not the
authors' own test, and they have not endorsed it.
"""

POST_URL = "https://hamel.dev/blog/posts/benchmarks/"
