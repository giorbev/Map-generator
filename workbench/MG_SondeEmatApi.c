#ifdef WORKBENCH
//! NET API entry point "MG_SondeEmat" (Map Generator Pro) : description d'un matériau (.emat), vanilla ou de mod,
//! par le Workbench lui-même. Lecture seule. Requête {"emat": "{GUID}chemin.emat"} ; réponse {"status", "message",
//! "material": {"ShaderClass": ..., <variables du matériau>}}.
//! Même sérialisation que GetResourceInfo (MaterialResourceInfo, WorkbenchGameCommon/ResourceInfo.c), sans passer
//! par le .meta, absent des fichiers du jeu empaquetés : Resource.Load suffit.
class MG_SondeEmatRequest : JsonApiStruct
{
	string emat;

	void MG_SondeEmatRequest()
	{
		RegV("emat");
	}
}

class MG_SondeEmatResponse : JsonApiStruct
{
	string status;
	string message;
	ref MaterialResourceInfo m_Info;

	void MG_SondeEmatResponse()
	{
		RegV("status");
		RegV("message");
	}

	override void OnPack()
	{
		if (m_Info)
			StoreObject("material", m_Info);
	}
}

class MG_SondeEmat : NetApiHandler
{
	override JsonApiStruct GetRequest()
	{
		return new MG_SondeEmatRequest();
	}

	override JsonApiStruct GetResponse(JsonApiStruct request)
	{
		MG_SondeEmatResponse resp = new MG_SondeEmatResponse();
		resp.status = "error";
		MG_SondeEmatRequest req = MG_SondeEmatRequest.Cast(request);
		if (!req || req.emat.IsEmpty())
		{
			resp.message = "missing emat";
			return resp;
		}
		Resource res = Resource.Load(req.emat);
		if (!res || !res.IsValid())
		{
			resp.message = "cannot load " + req.emat;
			return resp;
		}
		resp.m_Info = new MaterialResourceInfo(req.emat, true);
		resp.status = "ok";
		resp.message = req.emat;
		return resp;
	}
}
#endif
