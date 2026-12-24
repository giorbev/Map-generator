// Map Generator Pro: data classes of the 2D map vector lines (MGP_MapLines.c).
// Written by Map Generator Pro in Configs/Map/Lines/<world>/ of the map mod; do not edit by hand.
// This file is the same in every mod that uses it: keep it identical (same path, same content).

//! Drawing style of a map line.
enum MGP_EMapLineStyle
{
	QUAY,		//!< quay face, teeth toward the water (left of travel)
	TALUS,		//!< talus (IGN style), top edge with downslope barbs
	PONTOON,	//!< wooden pontoon outline
	ROCKS		//!< rock symbols of the game, one per point (no line)
}

//! One polyline of the 2D map.
[BaseContainerProps()]
class MGP_MapLine
{
	[Attribute("0", UIWidgets.ComboBox, "Drawing style", enums: ParamEnumArray.FromEnum(MGP_EMapLineStyle))]
	MGP_EMapLineStyle m_eStyle;

	[Attribute("-1", desc: "Last zoom layer where it is shown (0 = most zoomed in), -1 = default of the style")]
	int m_iMaxLayer;

	[Attribute(desc: "Polyline points (or symbol positions) as a flat world X, Z list")]
	ref array<float> m_aPoints;

	[Attribute(desc: "Talus barbs as a flat x1, z1, x2, z2 list (top point, foot point)")]
	ref array<float> m_aBarbs;
}

//! A set of map lines, usually one square of the map or one source.
[BaseContainerProps(configRoot: true)]
class MGP_MapLineSet
{
	[Attribute()]
	ref array<ref MGP_MapLine> m_aLines;
}

//! Index of every line set of one map, referenced by MGP_MapLinesModule in the map configs.
[BaseContainerProps(configRoot: true)]
class MGP_MapLinesIndex
{
	[Attribute(desc: "Line set configs", params: "conf class=MGP_MapLineSet")]
	ref array<ResourceName> m_aSets;
}
