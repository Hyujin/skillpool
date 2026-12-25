import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import AccountAdministration from "./AccountAdministration";

vi.mock("../../api/authFetch",()=>({authFetch:vi.fn(),API_BASE_URL:"http://127.0.0.1:8000"}));
const fetchApi=vi.mocked(authFetch);
const admin={id:1,full_name:"Test Admin",email:"admin@example.com",role:"admin",is_active:true};
const access={category:"workforce",episode_id:9,employment_version:3,eligibility:"REACTIVATION_REQUIRED",
  code:"ACCOUNT_INACTIVE",reactivation_required:true,account_active:false,pending_activation:false};
const json=(body:unknown,status=200)=>new Response(JSON.stringify(body),{status});
afterEach(()=>{vi.restoreAllMocks();fetchApi.mockReset();});

it("requires explicit account restoration and episode-bound confirmation",async()=>{
  const user=userEvent.setup();
  const confirm=vi.spyOn(window,"confirm").mockReturnValue(true);
  fetchApi.mockImplementation(async(path,options)=>{
    if(path.endsWith("/reactivation")){
      expect(JSON.parse(String(options?.body))).toEqual({confirm:true,reason:"Reviewed new employment",
        episode_id:9,employment_version:3,restore_account_activity:true});
      return json({...access,account_active:true,code:"ELIGIBLE",eligibility:"ELIGIBLE",reactivation_required:false},201);
    }
    if(path.endsWith("/employment-access")) return json(access);
    return json({accounts:[{id:2,email:"rehire@example.com",full_name:"Rehired Employee",role:"employee",
      is_active:false,pending_activation:false}],page:1,total:1,synthetic_enabled:false,employment_access_available:true});
  });
  render(<MemoryRouter><AccountAdministration employee={admin} onLogout={()=>{}}/></MemoryRouter>);
  await user.click(await screen.findByRole("button",{name:"Review employment access"}));
  expect(await screen.findByText("Current episode #9")).toBeInTheDocument();
  await user.type(screen.getByLabelText("Authorization reason"),"Reviewed new employment");
  const authorize=screen.getByRole("button",{name:"Authorize episode reactivation"});
  expect(authorize).toBeDisabled();
  await user.click(screen.getByLabelText("Explicitly restore administrative account activity"));
  await user.click(authorize);
  expect(confirm).toHaveBeenCalledWith("Authorize access for employment episode #9?");
  expect(await screen.findByText("Application access: Eligible")).toBeInTheDocument();
});
