// Map Generator Pro: vector lines on the 2D map (talus, quays, pontoons), drawn with custom map items linked together,
// and rock symbols (custom map items with the game's own icon).
// Data: line set configs listed in an index config (classes in MGP_MapLineData.c), written by Map Generator Pro.
// Entry point: MGP_MapLinesModule, added to the m_aModules of a map config with the index of the map (Map Generator
// Pro writes it in the map config it generates). The data is loaded once per index; map items are created only for
// the lines around the visible area, and only on the zoom layers where their style is shown. The work is spread
// over several frames.
// This file is the same in every mod that uses it: keep it identical (same path, same content).

//! Runtime state of one map line: bounding box and the map items currently drawn for it.
class MGP_MapLineEntry
{
	MGP_MapLine m_Line;
	float m_fMinX;
	float m_fMinZ;
	float m_fMaxX;
	float m_fMaxZ;
	int m_iWanted;		//!< generation in which the line is wanted
	int m_iQueued;		//!< generation in which the line was queued
	ref array<ref MapItem> m_aItems;		//!< line (and quay teeth); null when not drawn
	ref array<ref MapItem> m_aBarbItems;	//!< talus barbs; null when not drawn

	//------------------------------------------------------------------------------------------------
	void MGP_MapLineEntry(MGP_MapLine line)
	{
		m_Line = line;
		m_fMinX = float.MAX;
		m_fMinZ = float.MAX;
		m_fMaxX = -float.MAX;
		m_fMaxZ = -float.MAX;
		Extend(line.m_aPoints);
		Extend(line.m_aBarbs);
	}

	//------------------------------------------------------------------------------------------------
	protected void Extend(array<float> coords)
	{
		if (!coords)
			return;

		for (int i = 0; i + 1 < coords.Count(); i += 2)
		{
			m_fMinX = Math.Min(m_fMinX, coords[i]);
			m_fMaxX = Math.Max(m_fMaxX, coords[i]);
			m_fMinZ = Math.Min(m_fMinZ, coords[i + 1]);
			m_fMaxZ = Math.Max(m_fMaxZ, coords[i + 1]);
		}
	}

	//------------------------------------------------------------------------------------------------
	bool IsDrawn()
	{
		return m_aItems != null;
	}

	//------------------------------------------------------------------------------------------------
	bool HasBarbs()
	{
		return m_aBarbItems != null;
	}

	//------------------------------------------------------------------------------------------------
	int ItemCount()
	{
		int count;
		if (m_aItems)
			count += m_aItems.Count();

		if (m_aBarbItems)
			count += m_aBarbItems.Count();

		return count;
	}
}

//! Draws the map lines of one index as engine-rendered links between custom map items.
class MGP_MapLines
{
	// Quays: dark line, teeth toward the water (left of travel), in metres.
	static const float QUAY_WIDTH = 3;
	static const float QUAY_TOOTH_WIDTH = 1.5;
	static const float QUAY_TOOTH_SPACING = 8;
	static const float QUAY_TOOTH_LENGTH = 3;
	static const int QUAY_MAX_LAYER = 1;

	// Talus (IGN style): top-edge line thicker than the major contours (2.2), downslope barbs
	// as long as the talus is wide (given by the data).
	static const float TALUS_WIDTH = 3;
	static const float TALUS_BARB_WIDTH = 1.5;
	static const int TALUS_MAX_LAYER = 2;
	// Barbs only on the most zoomed-in layers (line alone above: about 3 times fewer map items).
	static const int TALUS_BARBS_MAX_LAYER = 0;

	// Wooden pontoons: brown outline (the fill is in the map background).
	static const float PONTOON_WIDTH = 1.5;
	static const int PONTOON_MAX_LAYER = 1;

	// Rock symbols: the game shows MDT_ROCKS on layers 0 to 2 (MapDescriptorVisibilityDefault.conf).
	static const string ROCKS_ICON = "rocks";
	static const float ROCKS_ICON_SIZE = 30;	// pixels, as in MapDescriptorDefaults.conf
	static const float ROCKS_ICON_MIN_SCALE = 0.75;
	static const float ROCKS_ICON_MAX_SCALE = 1.5;
	static const int ROCKS_MAX_LAYER = 2;

	// Streaming grid (terrain tile size) and extra ring of cells drawn around the view.
	static const float CELL_SIZE = 512;
	static const int CELL_MARGIN = 1;
	// Above this many visible cells nothing is drawn (safety net for zoomed-out views).
	static const int MAX_VISIBLE_CELLS = 100;
	// Same limit for the rock symbols, far fewer than the lines.
	static const int MAX_VISIBLE_CELLS_ROCKS = 400;
	// Time spent creating or removing map items per frame (ms); at least one line is handled per frame.
	static const int FRAME_BUDGET_MS = 4;

	// Batch statistics in the log (development only).
	static const bool DEBUG_LOG = false;

	protected static ResourceName s_sIndex;		//!< index whose lines are loaded
	protected static SCR_MapEntity s_MapEntity;	//!< map entity owning the drawn items
	protected static ref array<ref MGP_MapLineSet> s_aSets = {};
	protected static ref array<ref MGP_MapLineEntry> s_aEntries = {};
	protected static ref map<int, ref array<int>> s_mCellEntries = new map<int, ref array<int>>();

	// Current target
	protected static int s_iGeneration;
	protected static int s_iCellMinX = -1;
	protected static int s_iCellMinZ = -1;
	protected static int s_iCellMaxX = -1;
	protected static int s_iCellMaxZ = -1;
	protected static int s_iLayer = -2;
	protected static bool s_bWithBarbs;

	// Drawn lines and pending work
	protected static ref array<int> s_aDrawn = {};
	protected static ref array<int> s_aPending = {};
	protected static int s_iPendingPos;

	// Removed items, hidden and kept for reuse: the engine never frees a custom map item, even after
	// MapItem.Recycle(), and every item left on the map costs frame time, map closed included (measured).
	protected static ref array<ref MapItem> s_aFreePoints = {};
	protected static ref array<ref MapItem> s_aFreeSymbols = {};

	// Statistics of the current batch (debug log)
	protected static int s_iStatAdded;
	protected static int s_iStatRemoved;
	protected static int s_iStatBarbs;
	protected static int s_iStatFrames;
	protected static int s_iStatWorkMs;
	protected static int s_iStatMaxFrameMs;

	protected static ref Color s_QuayColor = new Color(0.12, 0.12, 0.12, 1);
	// Talus: IGN bistre hue, darker than the contour lines (m_LandColor 0.8 0.51 0.27) to stand out.
	protected static ref Color s_TalusColor = new Color(0.58, 0.33, 0.14, 1);
	protected static ref Color s_PontoonColor = new Color(0.43, 0.33, 0.22, 1);
	// Dark brown: not to be mistaken for the black triangles of the summits.
	protected static ref Color s_RocksColor = new Color(0.156, 0.065, 0.025, 1);

	//------------------------------------------------------------------------------------------------
	//! Loads the line sets listed in the index config and builds the cell index, once per index.
	static void Load(ResourceName indexConfig)
	{
		if (indexConfig == s_sIndex)
			return;

		Unload();
		s_sIndex = indexConfig;
		if (indexConfig.IsEmpty())
			return;

		int start = System.GetTickCount();
		MGP_MapLinesIndex index = MGP_MapLinesIndex.Cast(LoadConfig(indexConfig));
		if (!index || !index.m_aSets)
		{
			PrintFormat("[MGP_MapLines] cannot load index %1", indexConfig, level: LogLevel.WARNING);
			return;
		}

		foreach (ResourceName setName : index.m_aSets)
		{
			MGP_MapLineSet lineSet = MGP_MapLineSet.Cast(LoadConfig(setName));
			if (!lineSet || !lineSet.m_aLines)
			{
				PrintFormat("[MGP_MapLines] cannot load line set %1", setName, level: LogLevel.WARNING);
				continue;
			}

			s_aSets.Insert(lineSet);
			foreach (MGP_MapLine line : lineSet.m_aLines)
			{
				if (!line.m_aPoints || line.m_aPoints.Count() < 2)
					continue;

				if (line.m_eStyle != MGP_EMapLineStyle.ROCKS && line.m_aPoints.Count() < 4)
					continue;

				MGP_MapLineEntry entry = new MGP_MapLineEntry(line);
				int entryIndex = s_aEntries.Insert(entry);
				for (int cx = CellOf(entry.m_fMinX); cx <= CellOf(entry.m_fMaxX); cx++)
				{
					for (int cz = CellOf(entry.m_fMinZ); cz <= CellOf(entry.m_fMaxZ); cz++)
					{
						int key = CellKey(cx, cz);
						array<int> cellEntries = s_mCellEntries.Get(key);
						if (!cellEntries)
						{
							cellEntries = {};
							s_mCellEntries.Insert(key, cellEntries);
						}

						cellEntries.Insert(entryIndex);
					}
				}
			}
		}

		PrintFormat("[MGP_MapLines] loaded %1 sets, %2 lines, %3 cells in %4 ms", s_aSets.Count(), s_aEntries.Count(), s_mCellEntries.Count(), System.GetTickCount() - start);
	}

	//------------------------------------------------------------------------------------------------
	//! Removes the drawn lines and forgets the loaded data.
	protected static void Unload()
	{
		Clear();
		s_aSets.Clear();
		s_aEntries.Clear();
		s_mCellEntries.Clear();
		s_sIndex = string.Empty;
	}

	//------------------------------------------------------------------------------------------------
	protected static Managed LoadConfig(ResourceName resourceName)
	{
		Resource holder = BaseContainerTools.LoadContainer(resourceName);
		if (!holder || !holder.IsValid())
			return null;

		return BaseContainerTools.CreateInstanceFromContainer(holder.GetResource().ToBaseContainer());
	}

	//------------------------------------------------------------------------------------------------
	protected static int CellOf(float coord)
	{
		return Math.Floor(coord / CELL_SIZE);
	}

	//------------------------------------------------------------------------------------------------
	protected static int CellKey(int cx, int cz)
	{
		return cz * 1000 + cx;
	}

	//------------------------------------------------------------------------------------------------
	protected static int MaxLayer(MGP_MapLine line)
	{
		if (line.m_iMaxLayer >= 0)
			return line.m_iMaxLayer;

		MGP_EMapLineStyle style = line.m_eStyle;
		if (style == MGP_EMapLineStyle.ROCKS)
			return ROCKS_MAX_LAYER;

		if (style == MGP_EMapLineStyle.QUAY)
			return QUAY_MAX_LAYER;

		if (style == MGP_EMapLineStyle.PONTOON)
			return PONTOON_MAX_LAYER;

		return TALUS_MAX_LAYER;
	}

	//------------------------------------------------------------------------------------------------
	//! Called every map frame: retargets when the visible cells or the zoom layer changed, then works on
	//! the pending lines within the frame budget.
	static void Update(SCR_MapEntity mapEntity, ResourceName indexConfig)
	{
		if (!mapEntity)
			return;

		if (mapEntity != s_MapEntity)
		{
			Reset();
			s_MapEntity = mapEntity;
		}

		Load(indexConfig);
		if (s_aEntries.IsEmpty())
			return;

		int layer = mapEntity.GetLayerIndex();
		vector frameMin, frameMax;
		mapEntity.GetMapVisibleFrame(frameMin, frameMax);
		int minX = CellOf(Math.Min(frameMin[0], frameMax[0])) - CELL_MARGIN;
		int maxX = CellOf(Math.Max(frameMin[0], frameMax[0])) + CELL_MARGIN;
		int minZ = CellOf(Math.Min(frameMin[2], frameMax[2])) - CELL_MARGIN;
		int maxZ = CellOf(Math.Max(frameMin[2], frameMax[2])) + CELL_MARGIN;

		if (layer != s_iLayer || minX != s_iCellMinX || maxX != s_iCellMaxX || minZ != s_iCellMinZ || maxZ != s_iCellMaxZ)
			Retarget(layer, minX, maxX, minZ, maxZ);

		Work(mapEntity);
	}

	//------------------------------------------------------------------------------------------------
	//! Marks the wanted lines for the new view and queues every line whose drawing must change
	//! (removals first, they are cheaper and free the map before adding).
	protected static void Retarget(int layer, int minX, int maxX, int minZ, int maxZ)
	{
		s_iLayer = layer;
		s_iCellMinX = minX;
		s_iCellMaxX = maxX;
		s_iCellMinZ = minZ;
		s_iCellMaxZ = maxZ;
		s_bWithBarbs = layer >= 0 && layer <= TALUS_BARBS_MAX_LAYER;
		s_iGeneration++;

		array<int> wanted = {};
		int cellCount = (maxX - minX + 1) * (maxZ - minZ + 1);
		bool rocksOnly = cellCount > MAX_VISIBLE_CELLS;
		if (cellCount <= MAX_VISIBLE_CELLS_ROCKS)
		{
			for (int cx = minX; cx <= maxX; cx++)
			{
				for (int cz = minZ; cz <= maxZ; cz++)
				{
					array<int> cellEntries = s_mCellEntries.Get(CellKey(cx, cz));
					if (!cellEntries)
						continue;

					foreach (int entryIndex : cellEntries)
					{
						MGP_MapLineEntry entry = s_aEntries[entryIndex];
						if (entry.m_iWanted == s_iGeneration || layer < 0 || layer > MaxLayer(entry.m_Line))
							continue;

						if (rocksOnly && entry.m_Line.m_eStyle != MGP_EMapLineStyle.ROCKS)
							continue;

						entry.m_iWanted = s_iGeneration;
						wanted.Insert(entryIndex);
					}
				}
			}
		}

		s_aPending.Clear();
		s_iPendingPos = 0;
		foreach (int drawnIndex : s_aDrawn)
		{
			if (NeedsWork(s_aEntries[drawnIndex]))
				Queue(drawnIndex);
		}

		foreach (int wantedIndex : wanted)
		{
			if (NeedsWork(s_aEntries[wantedIndex]))
				Queue(wantedIndex);
		}
	}

	//------------------------------------------------------------------------------------------------
	protected static void Queue(int entryIndex)
	{
		MGP_MapLineEntry entry = s_aEntries[entryIndex];
		if (entry.m_iQueued == s_iGeneration)
			return;

		entry.m_iQueued = s_iGeneration;
		s_aPending.Insert(entryIndex);
	}

	//------------------------------------------------------------------------------------------------
	protected static bool WantsBarbs(MGP_MapLineEntry entry)
	{
		return s_bWithBarbs && entry.m_Line.m_eStyle == MGP_EMapLineStyle.TALUS && entry.m_iWanted == s_iGeneration;
	}

	//------------------------------------------------------------------------------------------------
	protected static bool NeedsWork(MGP_MapLineEntry entry)
	{
		bool wanted = entry.m_iWanted == s_iGeneration;
		return wanted != entry.IsDrawn() || WantsBarbs(entry) != entry.HasBarbs();
	}

	//------------------------------------------------------------------------------------------------
	//! Brings the pending lines to their target state until the frame budget is spent.
	protected static void Work(SCR_MapEntity mapEntity)
	{
		if (s_iPendingPos >= s_aPending.Count())
			return;

		int start = System.GetTickCount();
		while (s_iPendingPos < s_aPending.Count())
		{
			int entryIndex = s_aPending[s_iPendingPos];
			s_iPendingPos++;
			Sync(mapEntity, entryIndex);
			if (System.GetTickCount() - start >= FRAME_BUDGET_MS)
				break;
		}

		int spent = System.GetTickCount() - start;
		s_iStatFrames++;
		s_iStatWorkMs += spent;
		if (spent > s_iStatMaxFrameMs)
			s_iStatMaxFrameMs = spent;

		if (s_iPendingPos < s_aPending.Count())
			return;

		if (DEBUG_LOG)
		{
			int items;
			foreach (int shownIndex : s_aDrawn)
			{
				items += s_aEntries[shownIndex].ItemCount();
			}

			// PrintFormat takes at most 9 parameters.
			string viewText = string.Format("layer %1, cells x %2..%3 z %4..%5", s_iLayer, s_iCellMinX, s_iCellMaxX, s_iCellMinZ, s_iCellMaxZ);
			string workText = string.Format("%1 ms over %2 frames (max %3 ms/frame)", s_iStatWorkMs, s_iStatFrames, s_iStatMaxFrameMs);
			PrintFormat("[MGP_MapLines] %1: +%2 -%3 lines, %4 barb changes, %5 drawn, %6 items, %7",
				viewText, s_iStatAdded, s_iStatRemoved, s_iStatBarbs, s_aDrawn.Count(), items, workText);
		}

		s_iStatAdded = 0;
		s_iStatRemoved = 0;
		s_iStatBarbs = 0;
		s_iStatFrames = 0;
		s_iStatWorkMs = 0;
		s_iStatMaxFrameMs = 0;
	}

	//------------------------------------------------------------------------------------------------
	//! Brings one line to its current target: drawn or not, with or without barbs.
	protected static void Sync(SCR_MapEntity mapEntity, int entryIndex)
	{
		MGP_MapLineEntry entry = s_aEntries[entryIndex];
		if (entry.m_iWanted != s_iGeneration)
		{
			if (!entry.IsDrawn())
				return;

			ReleaseItems(entry.m_aBarbItems, false);
			entry.m_aBarbItems = null;
			ReleaseItems(entry.m_aItems, entry.m_Line.m_eStyle == MGP_EMapLineStyle.ROCKS);
			entry.m_aItems = null;
			s_aDrawn.RemoveItem(entryIndex);
			s_iStatRemoved++;
			return;
		}

		if (!entry.IsDrawn())
		{
			DrawLine(mapEntity, entry);
			s_aDrawn.Insert(entryIndex);
			s_iStatAdded++;
		}

		bool wantBarbs = WantsBarbs(entry);
		if (wantBarbs && !entry.HasBarbs())
		{
			entry.m_aBarbItems = {};
			DrawBarbs(mapEntity, entry.m_Line.m_aBarbs, TALUS_BARB_WIDTH, s_TalusColor, entry.m_aBarbItems);
			s_iStatBarbs++;
		}
		else if (!wantBarbs && entry.HasBarbs())
		{
			ReleaseItems(entry.m_aBarbItems, false);
			entry.m_aBarbItems = null;
			s_iStatBarbs++;
		}
	}

	//------------------------------------------------------------------------------------------------
	//! Forgets the items of a previous map entity (new map entity, or statics kept by the Workbench).
	static void Reset()
	{
		foreach (int entryIndex : s_aDrawn)
		{
			s_aEntries[entryIndex].m_aItems = null;
			s_aEntries[entryIndex].m_aBarbItems = null;
		}

		s_aFreePoints.Clear();
		s_aFreeSymbols.Clear();
		s_aDrawn.Clear();
		s_aPending.Clear();
		s_iPendingPos = 0;
		s_iLayer = -2;
	}

	//------------------------------------------------------------------------------------------------
	//! Removes every drawn line (map closed); the loaded data is kept.
	static void Clear()
	{
		if (DEBUG_LOG && !s_aDrawn.IsEmpty())
			PrintFormat("[MGP_MapLines] map closed: %1 lines removed", s_aDrawn.Count());

		foreach (int entryIndex : s_aDrawn)
		{
			MGP_MapLineEntry entry = s_aEntries[entryIndex];
			ReleaseItems(entry.m_aBarbItems, false);
			entry.m_aBarbItems = null;
			ReleaseItems(entry.m_aItems, entry.m_Line.m_eStyle == MGP_EMapLineStyle.ROCKS);
			entry.m_aItems = null;
		}

		s_aDrawn.Clear();
		s_aPending.Clear();
		s_iPendingPos = 0;
		s_iLayer = -2;
		s_iCellMinX = -1;
		s_iCellMaxX = -1;
		s_iCellMinZ = -1;
		s_iCellMaxZ = -1;
	}

	//------------------------------------------------------------------------------------------------
	//! Hides the items of a line and keeps them for the next lines to draw.
	protected static void ReleaseItems(array<ref MapItem> items, bool symbols)
	{
		if (!items)
			return;

		array<ref MapItem> freeItems = s_aFreePoints;
		if (symbols)
			freeItems = s_aFreeSymbols;

		foreach (MapItem item : items)
		{
			if (!item)
				continue;

			item.ClearLinks();
			item.SetVisible(false);
			freeItems.Insert(item);
		}
	}

	//------------------------------------------------------------------------------------------------
	//! Takes back a removed item, already set up, and shows it at X, Z; null when there is none left.
	protected static MapItem ReuseItem(array<ref MapItem> freeItems, float x, float z, array<ref MapItem> items)
	{
		int last = freeItems.Count() - 1;
		if (last < 0)
			return null;

		MapItem item = freeItems[last];
		items.Insert(item);
		freeItems.Remove(last);
		item.SetPos(x, z);
		item.SetVisible(true);
		return item;
	}

	//------------------------------------------------------------------------------------------------
	//! Draws the line itself (and the quay teeth); talus barbs are handled separately.
	protected static void DrawLine(SCR_MapEntity mapEntity, MGP_MapLineEntry entry)
	{
		entry.m_aItems = {};
		MGP_MapLine line = entry.m_Line;
		switch (line.m_eStyle)
		{
			case MGP_EMapLineStyle.QUAY:
			{
				DrawPolyline(mapEntity, line.m_aPoints, QUAY_WIDTH, s_QuayColor, entry.m_aItems);
				DrawTeeth(mapEntity, line.m_aPoints, s_QuayColor, entry.m_aItems);
				break;
			}

			case MGP_EMapLineStyle.TALUS:
			{
				DrawPolyline(mapEntity, line.m_aPoints, TALUS_WIDTH, s_TalusColor, entry.m_aItems);
				break;
			}

			case MGP_EMapLineStyle.PONTOON:
			{
				DrawPolyline(mapEntity, line.m_aPoints, PONTOON_WIDTH, s_PontoonColor, entry.m_aItems);
				break;
			}

			case MGP_EMapLineStyle.ROCKS:
			{
				DrawSymbols(mapEntity, line.m_aPoints, entry.m_aItems);
				break;
			}
		}
	}

	//------------------------------------------------------------------------------------------------
	//! Draws one polyline given as a flat X, Z list.
	protected static void DrawPolyline(SCR_MapEntity mapEntity, array<float> pts, float width, Color color, array<ref MapItem> items)
	{
		int pointCount = pts.Count() / 2;
		MapItem previous;
		for (int i = 0; i < pointCount; i++)
		{
			MapItem item = CreatePoint(mapEntity, pts[2 * i], pts[2 * i + 1], items);
			if (!item)
				return;

			if (previous)
				StyleLink(previous.LinkTo(item), width, color);

			previous = item;
		}
	}

	//------------------------------------------------------------------------------------------------
	//! Draws one straight segment between two world points.
	protected static void DrawSegment(SCR_MapEntity mapEntity, float x1, float z1, float x2, float z2, float width, Color color, array<ref MapItem> items)
	{
		MapItem a = CreatePoint(mapEntity, x1, z1, items);
		MapItem b = CreatePoint(mapEntity, x2, z2, items);
		if (a && b)
			StyleLink(a.LinkTo(b), width, color);
	}

	//------------------------------------------------------------------------------------------------
	//! Draws barbs given as a flat x1, z1, x2, z2 list.
	protected static void DrawBarbs(SCR_MapEntity mapEntity, array<float> barbs, float width, Color color, array<ref MapItem> items)
	{
		if (!barbs)
			return;

		for (int i = 0; i + 3 < barbs.Count(); i += 4)
		{
			DrawSegment(mapEntity, barbs[i], barbs[i + 1], barbs[i + 2], barbs[i + 3], width, color, items);
		}
	}

	//------------------------------------------------------------------------------------------------
	//! Quay teeth: short perpendicular strokes on the left of travel (water side), evenly spaced along the line.
	protected static void DrawTeeth(SCR_MapEntity mapEntity, array<float> pts, Color color, array<ref MapItem> items)
	{
		if (QUAY_TOOTH_SPACING <= 0)
			return;

		int pointCount = pts.Count() / 2;
		float carry = QUAY_TOOTH_SPACING * 0.5;
		for (int i = 0; i < pointCount - 1; i++)
		{
			float ax = pts[2 * i];
			float az = pts[2 * i + 1];
			float dx = pts[2 * i + 2] - ax;
			float dz = pts[2 * i + 3] - az;
			float segLength = Math.Sqrt(dx * dx + dz * dz);
			if (segLength < 0.01)
				continue;

			dx /= segLength;
			dz /= segLength;
			// Left normal in world X/Z (Z = north).
			float nx = -dz;
			float nz = dx;

			float t = carry;
			while (t <= segLength)
			{
				float px = ax + dx * t;
				float pz = az + dz * t;
				DrawSegment(mapEntity, px, pz, px + nx * QUAY_TOOTH_LENGTH, pz + nz * QUAY_TOOTH_LENGTH, QUAY_TOOTH_WIDTH, color, items);
				t += QUAY_TOOTH_SPACING;
			}

			carry = t - segLength;
		}
	}

	//------------------------------------------------------------------------------------------------
	//! Draws the game's rock symbol at each point of a flat X, Z list.
	protected static void DrawSymbols(SCR_MapEntity mapEntity, array<float> pts, array<ref MapItem> items)
	{
		// Same scale computation as SCR_DescriptorDefIcon.SetDefaults.
		int quadSize = SCR_DescriptorDefaultsBase.s_iImageSetIconSize;
		float referencePPU = SCR_DescriptorDefaultsBase.s_fReferencePPU;
		if (quadSize <= 0 || referencePPU <= 0)
			return;

		float scale = (ROCKS_ICON_SIZE / quadSize) / referencePPU;
		for (int i = 0; i + 1 < pts.Count(); i += 2)
		{
			if (ReuseItem(s_aFreeSymbols, pts[i], pts[i + 1], items))
				continue;

			MapItem item = mapEntity.CreateCustomMapItem();
			if (!item)
				return;

			item.SetBaseType(EMapDescriptorType.MDT_ROCKS);
			item.SetImageDef(ROCKS_ICON);
			item.SetPos(pts[i], pts[i + 1]);
			item.SetVisible(true);

			MapDescriptorProps props = item.GetProps();
			if (props)
			{
				props.SetImageDef(ROCKS_ICON);
				props.SetIconSize(scale, ROCKS_ICON_MIN_SCALE * scale, ROCKS_ICON_MAX_SCALE * scale);
				props.SetFrontColor(s_RocksColor);
				props.SetIconVisible(true);
				props.SetTextVisible(false);
				props.SetVisible(true);
				props.Activate(true);
				item.SetProps(props);
			}

			items.Insert(item);
		}
	}

	//------------------------------------------------------------------------------------------------
	//! Creates an anchor item without icon or text at X, Z.
	protected static MapItem CreatePoint(SCR_MapEntity mapEntity, float x, float z, array<ref MapItem> items)
	{
		MapItem item = ReuseItem(s_aFreePoints, x, z, items);
		if (item)
			return item;

		item = mapEntity.CreateCustomMapItem();
		if (!item)
			return null;

		item.SetBaseType(EMapDescriptorType.MDT_QUAY);
		item.SetPos(x, z);
		item.SetVisible(true);

		MapDescriptorProps props = item.GetProps();
		if (props)
		{
			props.SetIconVisible(false);
			props.SetTextVisible(false);
			props.SetVisible(true);
			props.Activate(true);
			item.SetProps(props);
		}

		items.Insert(item);
		return item;
	}

	//------------------------------------------------------------------------------------------------
	//! Applies width and colour to a link.
	protected static void StyleLink(MapLink link, float width, Color color)
	{
		if (!link)
			return;

		MapLinkProps props = link.GetMapLinkProps();
		if (!props)
			return;

		props.SetLineType(EMapLineType.LT_NO_OUTLINE);
		props.SetLineWidth(width);
		props.SetLineColor(color);
		props.SetVisible(true);
	}
}

//! Map module drawing the vector lines of one map: add it to the m_aModules of a map config.
[BaseContainerProps()]
class MGP_MapLinesModule : SCR_MapModuleBase
{
	[Attribute("", UIWidgets.ResourceNamePicker, "Index of the line sets of this map", params: "conf class=MGP_MapLinesIndex")]
	protected ResourceName m_sIndex;

	//------------------------------------------------------------------------------------------------
	override void Init()
	{
		MGP_MapLines.Load(m_sIndex);
	}

	//------------------------------------------------------------------------------------------------
	override void Update(float timeSlice)
	{
		MGP_MapLines.Update(m_MapEntity, m_sIndex);
	}

	//------------------------------------------------------------------------------------------------
	override protected void OnMapClose(MapConfiguration config)
	{
		MGP_MapLines.Clear();
	}
}
