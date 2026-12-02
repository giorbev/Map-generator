#ifdef WORKBENCH
//! NET API entry point "MG_SondeTerrain" (Map Generator Pro) : propriétés des entités terrain du monde ouvert
//! (classes contenant « Terrain »), telles que l'éditeur les décrit. Lecture seule, marche sur un monde verrouillé.
//! Requête {} ; réponse {"status", "message", "terrains": [{"class", "name", <variables>}]}.
//! Sérialisation : ContainerJSONSerializer de BI (WorkbenchGameCommon/ResourceInfo.c), comme GetResourceInfo.
class MG_SondeTerrainItem : JsonApiStruct
{
	protected IEntitySource m_Src;

	void MG_SondeTerrainItem(IEntitySource src)
	{
		m_Src = src;
	}

	override void OnPack()
	{
		StoreString("class", m_Src.GetClassName());
		StoreString("name", m_Src.GetName());
		ContainerJSONSerializer.WriteVars(this, m_Src, false);
	}
}

class MG_SondeTerrainResponse : JsonApiStruct
{
	string status;
	string message;
	ref array<ref MG_SondeTerrainItem> m_Items = {};

	void MG_SondeTerrainResponse()
	{
		RegV("status");
		RegV("message");
	}

	override void OnPack()
	{
		StartArray("terrains");
		foreach (MG_SondeTerrainItem it : m_Items)
			ItemObject(it);
		EndArray();
	}
}

class MG_SondeTerrain : NetApiHandler
{
	override JsonApiStruct GetRequest()
	{
		return new JsonApiStruct();
	}

	override JsonApiStruct GetResponse(JsonApiStruct request)
	{
		MG_SondeTerrainResponse resp = new MG_SondeTerrainResponse();
		resp.status = "error";
		WorldEditor we = Workbench.GetModule(WorldEditor);
		if (!we)
		{
			resp.message = "WorldEditor module not loaded";
			return resp;
		}
		WorldEditorAPI api = we.GetApi();
		if (!api || !api.GetWorld())
		{
			resp.message = "no world open";
			return resp;
		}
		int count = api.GetEditorEntityCount();
		for (int i = 0; i < count; i++)
		{
			IEntitySource src = api.GetEditorEntity(i);
			if (!src)
				continue;
			string cls = src.GetClassName();
			if (cls.Contains("Terrain"))
				resp.m_Items.Insert(new MG_SondeTerrainItem(src));
		}
		resp.status = "ok";
		resp.message = string.Format("%1 entité(s) terrain sur %2", resp.m_Items.Count(), count);
		return resp;
	}
}
#endif
