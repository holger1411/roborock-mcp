"""Sanity: package and key third-party surfaces import."""


def test_package_imports():
    import roborock_mcp

    assert roborock_mcp.__version__


def test_roborock_devices_surface():
    from roborock.devices.device_manager import UserParams, create_device_manager  # noqa: F401
    from roborock.devices.traits.v1 import PropertiesApi  # noqa: F401


def test_fastmcp_imports():
    from mcp.server.fastmcp import FastMCP  # noqa: F401
