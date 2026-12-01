#ifdef WORKBENCH
//! NET API entry point "MG_ExportCarte" (Map Generator Pro, d'après MG_ExportEntities de Ben) : données de carte
//! du monde ouvert, sans décoder aucun fichier. Lecture seule. Requête {"file": chemin absolu} (facultatif, sinon
//! $profile:MapGen/carte.txt), une ligne par objet :
//!   B <classe de l'entité> <prefab> <x> <z> <yaw> <x1> <z1> <x2> <z2> <x3> <z3> <x4> <z4>
//!       objet racine (hors végétation) : rectangle orienté = boîte locale du modèle (GetBounds) passée en monde
//!   R <prefab du générateur> <largeur> <fermée 0/1> <x z x z ...>
//!       route : forme portant un RoadGeneratorEntity, courbe exacte (GenerateTesselatedShape), largeur GetRoadWidth
//!   S <classes des générateurs, séparées par | ou -> <fermée 0/1> <x z x z ...>
//!       autre forme (forêt, rivière, champ...), courbe exacte
//! Coordonnées monde en mètres (x vers l'est, z vers le nord).
class MG_ExportCarteResponse : JsonApiStruct
{
	string status;
	string message;
	string file;

	void MG_ExportCarteResponse()
	{
		RegV("status");
		RegV("message");
		RegV("file");
	}
}

class MG_ExportCarteRequest : JsonApiStruct
{
	string file;

	void MG_ExportCarteRequest()
	{
		RegV("file");
	}
}

class MG_ExportCarte : NetApiHandler
{
	static const string FILE = "$profile:MapGen/carte.txt";

	override JsonApiStruct GetRequest()
	{
		return new MG_ExportCarteRequest();
	}

	protected static string N(float v)
	{
		return v.ToString(-1, 2);
	}

	protected static string Prefab(IEntity e)
	{
		if (!e)
			return "-";
		EntityPrefabData pd = e.GetPrefabData();
		if (!pd)
			return "-";
		string pn = pd.GetPrefabName();
		if (pn.IsEmpty())
			return "-";
		return pn;
	}

	//! points monde de la courbe exacte d'une forme, " x z x z ..."
	protected static string Courbe(ShapeEntity shape)
	{
		array<vector> pts = {};
		shape.GenerateTesselatedShape(pts);
		if (pts.Count() < 2)
		{
			pts.Clear();
			shape.GetPointsPositions(pts);
		}
		string s;
		foreach (vector p : pts)
		{
			vector w = shape.CoordToParent(p);
			s += " " + N(w[0]) + " " + N(w[2]);
		}
		return s;
	}

	override JsonApiStruct GetResponse(JsonApiStruct request)
	{
		MG_ExportCarteResponse resp = new MG_ExportCarteResponse();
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
			resp.message = "no world open in edit mode";
			return resp;
		}

		string chemin = FILE;
		MG_ExportCarteRequest req = MG_ExportCarteRequest.Cast(request);
		if (req && !req.file.IsEmpty())
			chemin = req.file;
		else
			FileIO.MakeDirectory("$profile:MapGen");
		FileHandle fh = FileIO.OpenFile(chemin, FileMode.WRITE);
		if (!fh)
		{
			resp.message = "cannot write " + chemin;
			return resp;
		}

		int nB, nR, nS, nVeg;
		int count = api.GetEditorEntityCount();
		for (int i = 0; i < count; i++)
		{
			IEntitySource src = api.GetEditorEntity(i);
			if (!src || src.GetParent())
				continue;
			IEntity ent = api.SourceToEntity(src);
			if (!ent)
				continue;

			ShapeEntity shape = ShapeEntity.Cast(ent);
			if (shape)
			{
				string ferme = "0";
				if (shape.IsClosed())
					ferme = "1";
				string gens;
				string route;
				float largeur;
				for (int c = 0; c < src.GetNumChildren(); c++)
				{
					IEntitySource cs = IEntitySource.Cast(src.GetChild(c));
					if (!cs)
						continue;
					IEntity ce = api.SourceToEntity(cs);
					RoadGeneratorEntity rg = RoadGeneratorEntity.Cast(ce);
					if (rg && route.IsEmpty())
					{
						route = Prefab(ce);
						largeur = rg.GetRoadWidth();
					}
					if (!gens.IsEmpty())
						gens += "|";
					gens += cs.GetClassName();
				}
				if (gens.IsEmpty())
					gens = "-";
				if (!route.IsEmpty())
				{
					fh.WriteLine("R " + route + " " + N(largeur) + " " + ferme + Courbe(shape));
					nR++;
				}
				else
				{
					fh.WriteLine("S " + gens + " " + ferme + Courbe(shape));
					nS++;
				}
				continue;
			}

			string pn = Prefab(ent);
			if (pn == "-")
				continue;
			if (pn.Contains("/Vegetation/"))
			{
				nVeg++;
				continue;
			}
			vector bmin, bmax;
			ent.GetBounds(bmin, bmax);
			vector c1 = ent.CoordToParent(Vector(bmin[0], 0, bmin[2]));
			vector c2 = ent.CoordToParent(Vector(bmax[0], 0, bmin[2]));
			vector c3 = ent.CoordToParent(Vector(bmax[0], 0, bmax[2]));
			vector c4 = ent.CoordToParent(Vector(bmin[0], 0, bmax[2]));
			vector o = ent.GetOrigin();
			string line = "B " + ent.ClassName() + " " + pn + " " + N(o[0]) + " " + N(o[2]) + " " + N(ent.GetYawPitchRoll()[0]);
			line += " " + N(c1[0]) + " " + N(c1[2]) + " " + N(c2[0]) + " " + N(c2[2]);
			line += " " + N(c3[0]) + " " + N(c3[2]) + " " + N(c4[0]) + " " + N(c4[2]);
			fh.WriteLine(line);
			nB++;
		}
		fh.Close();

		resp.status = "ok";
		resp.file = chemin;
		resp.message = string.Format("%1 objets, %2 routes, %3 formes (%4 végétaux ignorés)", nB, nR, nS, nVeg);
		Print("[MGP] export carte : " + resp.message, LogLevel.NORMAL);
		return resp;
	}
}
#endif
