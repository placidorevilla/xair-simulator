"""catalog/nodes.yaml must agree with the catalog (every leaf exists, same type)."""
from xairsim.catalog import Catalog
from xairsim.nodes import Nodes


def test_nodes_match_catalog():
    cat, nodes = Catalog.load(), Nodes.load()
    assert len(nodes.by_path) > 700
    for node in nodes.by_path.values():
        tags = "f" * len(node.leaves) if node.tags == "fx" else node.tags     # fx par: per effect type
        assert len(node.leaves) == len(tags), node.path
        for key, tag in zip(node.leaves, tags):
            if "/_" in key:
                continue
            assert key in cat.params, key
            assert tag == "x" or cat.params[key].type in (tag, "x"), key
